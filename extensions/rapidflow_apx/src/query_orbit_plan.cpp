#include "rapidflow_apx/query_orbit_plan.h"
#include "rapidflow_apx/query_plan.h"

#include <algorithm>
#include <array>
#include <limits>
#include <new>
#include <stdexcept>

namespace rapidflow_apx {
namespace {

constexpr uint32_t absent = std::numeric_limits<uint32_t>::max();
using Vertex = uint16_t;
static_assert(OrbitLimits::max_query_vertices <= std::numeric_limits<Vertex>::max());

struct CapExceeded { OrbitCap cap; };
struct InvalidCertificate {};

size_t product(size_t a, size_t b) {
    if (b && a > std::numeric_limits<size_t>::max() / b) throw CapExceeded{OrbitCap::BYTES};
    return a * b;
}

#ifdef APX_ORBIT_TEST_ACCESS
thread_local OrbitStage allocation_fault = OrbitStage::NONE;
#endif

void require(bool valid) {
    if (!valid) throw InvalidCertificate{};
}

void charge(size_t& used, size_t limit, size_t amount, OrbitCap cap) {
    if (amount > limit - used) throw CapExceeded{cap};
    used += amount;
}

struct Cell {
    uint32_t edge = absent;
    uint32_t directed = absent;
};

} // namespace

class QueryOrbitBuilder {
public:
    QueryOrbitBuilder(const ApxQueryPlan& query, const OrbitLimits& limits)
        : query_(query), n_(query.get_vertices_count()) { report_.limits = limits; }

    QueryOrbitResult build() {
        std::optional<QueryOrbitPlan> result;
        execute([&] {
            load_query();
            report_.stage = OrbitStage::ENUMERATION;
            enumerate(0);
            require(identity_count_ == 1);
            QueryOrbitPlan plan;
            plan.n_ = n_;
            plan.d_ = d_;
            plan.automorphisms_ = report_.automorphisms;
            plan.k_ = query_.get_k();
            plan.lambda_ = query_.get_lambda();
            partition(plan);
            build_witnesses(plan);
            release_group();
            witness_index_.reset();
            live_bytes_ -= d_ * sizeof(size_t);
            certify(plan);
            result.emplace(std::move(plan));
        });
        return {report_, std::move(result)};
    }

    OrbitReport verify(const QueryOrbitPlan& plan) {
        execute([&] {
            load_query();
            certify(plan);
        });
        return report_;
    }

private:
    template<class Fn>
    void execute(Fn fn) {
        try {
            fn();
            report_.status = OrbitStatus::COMPLETE;
        } catch (const CapExceeded& error) {
            report_.status = OrbitStatus::FALLBACK_CAP;
            report_.cap = error.cap;
        } catch (const InvalidCertificate&) {
            report_.status = OrbitStatus::INTEGRITY_FAILURE;
        } catch (const std::bad_alloc&) {
            report_.status = OrbitStatus::FALLBACK_OPTIONAL_ALLOCATION;
        }
    }

    void work(size_t count = 1) {
        charge(report_.work, report_.limits.work, count, OrbitCap::WORK);
    }

    void operation(size_t& used, size_t limit, OrbitCap cap) {
        if (used == limit) throw CapExceeded{cap};
        work();
        ++used;
    }

    template<class T>
    std::unique_ptr<T[]> allocate(size_t count) {
        if (count == 0) return {};
        const auto bytes = product(count, sizeof(T));
        if (bytes > report_.limits.bytes - live_bytes_) throw CapExceeded{OrbitCap::BYTES};
        work(count); // Also bounds value initialization.
#ifdef APX_ORBIT_TEST_ACCESS
        if (report_.stage == allocation_fault) {
            allocation_fault = OrbitStage::NONE;
            throw std::bad_alloc{};
        }
#endif
        auto array = std::make_unique<T[]>(count);
        live_bytes_ += bytes;
        report_.peak_bytes = std::max(report_.peak_bytes, live_bytes_);
        return array;
    }

    Cell& cell(size_t u, size_t v) { return cells_[u * n_ + v]; }
    const Cell& cell(size_t u, size_t v) const { return cells_[u * n_ + v]; }

    void load_query() {
        report_.stage = OrbitStage::QUERY;
        if (n_ > OrbitLimits::max_query_vertices) throw CapExceeded{OrbitCap::QUERY_VERTICES};
        require(n_ >= 2 && query_.get_lambda() > query_.get_k());
        const auto& order = query_.get_canonical_order();
        require(order.size() == n_);
        work(n_);
        for (uint32_t u : order) {
            require(u < n_ && !used_[u]);
            used_[u] = true;
        }
        work(n_);
        std::fill_n(used_.begin(), n_, false);
        const size_t m = query_.get_edges().size();
        require(m <= product(n_, n_ - 1) / 2);
        d_ = product(2, m);
        cells_ = allocate<Cell>(product(n_, n_));
        work(m);
        for (uint32_t i = 0; i < m; ++i) {
            const auto& edge = query_.get_edge(i);
            require(edge.u < n_ && edge.v < n_ && edge.u != edge.v);
            require(cell(edge.u, edge.v).edge == absent);
            cell(edge.u, edge.v).edge = i;
            cell(edge.v, edge.u).edge = i;
        }
    }

    bool equal_relation(size_t u, size_t v, size_t pu, size_t pv) {
        operation(report_.pair_checks, report_.limits.pair_checks, OrbitCap::PAIR_CHECKS);
        const uint32_t a = cell(u, v).edge, b = cell(pu, pv).edge;
        if (a == absent || b == absent) return a == b;
        return query_.get_edge(a).label == query_.get_edge(b).label;
    }

    bool same_label(size_t u, size_t v) const {
        return query_.get_vertex_label(u) == query_.get_vertex_label(v);
    }

    // Independent of the partial-assignment decisions. Validate all vertices
    // before treating permutation values as pair-matrix indices.
    void verify_automorphism(const Vertex* permutation) {
        std::array<bool, OrbitLimits::max_query_vertices> seen{};
        work(n_);
        for (size_t u = 0; u < n_; ++u) {
            const Vertex v = permutation[u];
            require(v < n_ && !seen[v] && same_label(u, v));
            seen[v] = true;
        }
        for (size_t u = 0; u < n_; ++u) {
            for (size_t v = 0; v < u; ++v) require(equal_relation(u, v, permutation[u], permutation[v]));
        }
    }

    void release_group() noexcept {
        group_.reset();
        live_bytes_ -= group_capacity_ * n_ * sizeof(Vertex);
        group_capacity_ = 0;
    }

    void save_automorphism() {
        // Admission precedes validation and storage for the next accepted leaf.
        if (report_.automorphisms == report_.limits.automorphisms) throw CapExceeded{OrbitCap::AUTOMORPHISMS};
        verify_automorphism(permutation_.data());
        work(n_);
        bool identity = true;
        for (size_t u = 0; u < n_; ++u) identity &= permutation_[u] == u;
        if (identity) ++identity_count_;

        if (report_.automorphisms == group_capacity_) {
            const size_t step = std::min(group_capacity_, report_.limits.automorphisms - group_capacity_);
            const size_t capacity = group_capacity_ == 0 ? 1 : group_capacity_ + step;
            auto larger = allocate<Vertex>(product(capacity, n_));
            const size_t existing = product(group_capacity_, n_);
            work(existing);
            // Earlier slots were fully initialized and fit in the larger array.
            for (size_t i = 0; i < existing; ++i) larger[i] = group_[i];
            release_group();
            group_ = std::move(larger);
            group_capacity_ = capacity;
        }
        work(n_);
        std::copy_n(permutation_.begin(), n_, group_.get() + report_.automorphisms * n_);
        ++report_.automorphisms;
    }

    void enumerate(size_t depth) {
        if (depth == n_) {
            save_automorphism();
            return;
        }
        const auto& order = query_.get_canonical_order();
        const uint32_t u = order[depth];
        for (uint32_t v : order) {
            operation(report_.assignments, report_.limits.assignments, OrbitCap::ASSIGNMENTS);
            if (used_[v] || !same_label(u, v)) continue;
            bool consistent = true;
            for (size_t j = 0; j < depth; ++j) {
                const uint32_t other = order[j];
                if (!equal_relation(u, other, v, permutation_[other])) {
                    consistent = false;
                    break;
                }
            }
            if (!consistent) continue;
            permutation_[u] = static_cast<Vertex>(v);
            used_[v] = true;
            enumerate(depth + 1);
            used_[v] = false;
        }
    }

    DirectedAnchor anchor(uint32_t source, uint32_t target, uint32_t edge) const {
        return {edge, source, target,
                {query_.get_vertex_label(source), query_.get_edge(edge).label, query_.get_vertex_label(target)}};
    }

    void partition(QueryOrbitPlan& plan) {
        report_.stage = OrbitStage::PARTITION;
        plan.anchors_ = allocate<DirectedAnchor>(d_);
        plan.reps_ = allocate<uint32_t>(d_);
        witness_index_ = allocate<size_t>(d_);

        const auto& order = query_.get_canonical_order();
        work(product(n_, n_));
        uint32_t idx = 0;
        for (uint32_t u : order) {
            for (uint32_t v : order) {
                auto& entry = cell(u, v);
                if (entry.edge == absent) continue;
                require(idx < d_);
                entry.directed = idx;
                plan.anchors_[idx++] = anchor(u, v, entry.edge);
            }
        }
        require(idx == d_);
        work(d_);
        std::fill_n(plan.reps_.get(), d_, absent);
        work(d_);
        for (uint32_t i = 0; i < d_; ++i) {
            if (plan.reps_[i] != absent) continue;
            const auto& a = plan.anchors_[i];
            // Full group: the distinct images of one representative are its orbit.
            for (size_t p = 0; p < report_.automorphisms; ++p) {
                operation(report_.anchor_images, report_.limits.anchor_images, OrbitCap::ANCHOR_IMAGES);
                const Vertex* perm = group_.get() + p * n_;
                const uint32_t j = cell(perm[a.source], perm[a.target]).directed;
                require(j < d_ && j >= i && a.labels == plan.anchors_[j].labels);
                if (plan.reps_[j] == absent) {
                    plan.reps_[j] = i;
                    witness_index_[j] = p;
                }
                require(plan.reps_[j] == i);
            }
        }
    }

    // Fixed-width merge passes with an explicit bound on all comparisons and moves.
    template<class Less>
    void sort_indices(uint32_t* indices, uint32_t* scratch, Less less) {
        work(d_);
        for (uint32_t i = 0; i < d_; ++i) indices[i] = i;
        uint32_t* src = indices;
        uint32_t* dst = scratch;
        for (size_t width = 1; width < d_; width *= 2) {
            work(d_); // Each output slot takes at most one comparison and assignment.
            for (size_t start = 0; start < d_; start += 2 * width) {
                const size_t middle = std::min(start + width, d_);
                const size_t end = std::min(start + 2 * width, d_);
                size_t left = start, right = middle;
                for (size_t i = start; i < end; ++i) {
                    if (left < middle && (right == end || less(src[left], src[right]))) dst[i] = src[left++];
                    else dst[i] = src[right++];
                }
            }
            std::swap(src, dst);
        }
        if (src != indices) {
            work(d_);
            std::copy_n(src, d_, indices);
        }
    }

    static bool orbit_less(const QueryOrbitPlan& plan, uint32_t a, uint32_t b) {
        return std::tie(plan.reps_[a], a) < std::tie(plan.reps_[b], b);
    }
    static bool label_less(const QueryOrbitPlan& plan, uint32_t a, uint32_t b) {
        const auto& left = plan.anchors_[a].labels;
        const auto& right = plan.anchors_[b].labels;
        return left == right ? a < b : left < right;
    }

    void build_witnesses(QueryOrbitPlan& plan) {
        report_.stage = OrbitStage::WITNESSES;
        plan.ranks_ = allocate<uint32_t>(n_);
        plan.labels_ = allocate<uint32_t>(n_);
        work(n_);
        for (size_t u = 0; u < n_; ++u) {
            plan.ranks_[u] = query_.get_canonical_order()[u];
            plan.labels_[u] = query_.get_vertex_label(u);
        }
        const size_t coordinates = product(d_, n_);
        plan.forward_ = allocate<Vertex>(coordinates);
        plan.inverse_ = allocate<Vertex>(coordinates);
        work(coordinates);
        for (size_t i = 0; i < d_; ++i) {
            require(plan.reps_[i] != absent && witness_index_[i] < report_.automorphisms);
            const Vertex* p = group_.get() + witness_index_[i] * n_;
            for (size_t u = 0; u < n_; ++u) {
                const Vertex v = plan.reps_[i] == i ? static_cast<Vertex>(u) : p[u];
                plan.forward_[i * n_ + u] = v;
                plan.inverse_[i * n_ + v] = static_cast<Vertex>(u);
            }
        }
        plan.by_orbit_ = allocate<uint32_t>(d_);
        plan.by_labels_ = allocate<uint32_t>(d_);
        auto scratch = allocate<uint32_t>(d_);
        sort_indices(plan.by_orbit_.get(), scratch.get(),
                     [&](uint32_t a, uint32_t b) { return orbit_less(plan, a, b); });
        sort_indices(plan.by_labels_.get(), scratch.get(),
                     [&](uint32_t a, uint32_t b) { return label_less(plan, a, b); });
        scratch.reset();
        live_bytes_ -= d_ * sizeof(uint32_t);
    }

    void certify(const QueryOrbitPlan& plan) {
        report_.stage = OrbitStage::CERTIFICATE;
        require(plan.n_ == n_ && plan.d_ == d_ && plan.automorphisms_ > 0);
        require(plan.k_ == query_.get_k() && plan.lambda_ == query_.get_lambda());
        require(plan.ranks_ && plan.labels_ && plan.anchors_ && plan.reps_ &&
                plan.by_orbit_ && plan.by_labels_ && plan.forward_ && plan.inverse_);
        work(n_);
        for (size_t u = 0; u < n_; ++u) {
            require(plan.ranks_[u] == query_.get_canonical_order()[u]);
            require(plan.labels_[u] == query_.get_vertex_label(u));
        }
        // Reconstruct the canonical domain directly from the query. This checks
        // both original edge indices and each orientation, including omission.
        work(product(n_, n_));
        size_t i = 0;
        for (auto u : query_.get_canonical_order()) {
            for (auto v : query_.get_canonical_order()) {
                const uint32_t idx = cell(u, v).edge;
                if (idx == absent) continue;
                require(i < d_);
                const auto expected = anchor(u, v, idx);
                const auto& actual = plan.anchors_[i++];
                require(actual.edge_index == idx && actual.source == u && actual.target == v &&
                        actual.labels == expected.labels);
            }
        }
        require(i == d_);

        work(d_);
        for (i = 0; i < d_; ++i) {
            const uint32_t rep = plan.reps_[i];
            require(rep <= i && plan.reps_[rep] == rep);
        }
        auto seen = allocate<bool>(d_);
        work(d_); // One count-bound check per member in the certified block order.
        size_t block_size = 0;
        uint32_t previous_rep = absent;
        for (i = 0; i < d_; ++i) {
            work();
            const uint32_t orbit_member = plan.by_orbit_[i];
            const uint32_t triple_member = plan.by_labels_[i];
            require(orbit_member < d_ && triple_member < d_ && !seen[orbit_member]);
            seen[orbit_member] = true;
            if (i) {
                require(orbit_less(plan, plan.by_orbit_[i - 1], orbit_member));
                require(label_less(plan, plan.by_labels_[i - 1], triple_member));
            }

            const uint32_t ordered_rep = plan.reps_[orbit_member];
            block_size = ordered_rep == previous_rep ? block_size + 1 : 1;
            previous_rep = ordered_rep;
            require(block_size <= plan.automorphisms_);

            const auto* p = plan.forward(i);
            const auto* inv = plan.inverse(i);
            const uint32_t rep = plan.reps_[i];
            if (rep == i) {
                work(n_);
                for (size_t u = 0; u < n_; ++u) require(p[u] == u && inv[u] == u);
            } else {
                verify_automorphism(p);
                work(n_);
                for (size_t u = 0; u < n_; ++u) {
                    require(inv[u] < n_ && p[inv[u]] == u && inv[p[u]] == u);
                }
            }
            const auto& a = plan.anchors_[rep];
            const auto& b = plan.anchors_[i];
            require(a.labels == b.labels && p[a.source] == b.source && p[a.target] == b.target);
        }
    }

    const ApxQueryPlan& query_;
    const size_t n_;
    size_t d_ = 0, live_bytes_ = 0, group_capacity_ = 0, identity_count_ = 0;
    OrbitReport report_;
    std::unique_ptr<Cell[]> cells_;
    std::unique_ptr<Vertex[]> group_;
    std::unique_ptr<size_t[]> witness_index_;
    std::array<Vertex, OrbitLimits::max_query_vertices> permutation_{};
    std::array<bool, OrbitLimits::max_query_vertices> used_{};
};

QueryOrbitPlan::QueryOrbitPlan(QueryOrbitPlan&& other) noexcept
    : n_(std::exchange(other.n_, 0)), d_(std::exchange(other.d_, 0)),
      automorphisms_(std::exchange(other.automorphisms_, 0)),
      k_(std::exchange(other.k_, 0)), lambda_(std::exchange(other.lambda_, 0)),
      anchors_(std::move(other.anchors_)), ranks_(std::move(other.ranks_)),
      labels_(std::move(other.labels_)), reps_(std::move(other.reps_)),
      by_orbit_(std::move(other.by_orbit_)), by_labels_(std::move(other.by_labels_)),
      forward_(std::move(other.forward_)), inverse_(std::move(other.inverse_)) {}

std::pair<size_t, size_t> QueryOrbitPlan::label_range(const LabelTriple& labels) const noexcept {
    if (d_ == 0 || !anchors_ || !by_labels_) return {0, 0};
    const auto* begin = by_labels_.get();
    const auto* end = begin + d_;
    const auto* first = std::lower_bound(begin, end, labels, [&](uint32_t i, const LabelTriple& key) {
        return anchors_[i].labels < key;
    });
    const auto* last = std::upper_bound(first, end, labels, [&](const LabelTriple& key, uint32_t i) {
        return key < anchors_[i].labels;
    });
    return {static_cast<size_t>(first - begin), static_cast<size_t>(last - begin)};
}

const uint16_t* QueryOrbitPlan::forward(size_t member) const {
    if (member >= d_ || !forward_) throw std::out_of_range("Invalid orbit witness member");
    return forward_.get() + member * n_;
}

const uint16_t* QueryOrbitPlan::inverse(size_t member) const {
    if (member >= d_ || !inverse_) throw std::out_of_range("Invalid orbit witness member");
    return inverse_.get() + member * n_;
}

QueryOrbitResult build_query_orbit_plan(const ApxQueryPlan& query, bool enabled, const OrbitLimits& limits) {
    if (!enabled) {
        OrbitReport report;
        report.limits = limits;
        return {report, {}};
    }
    return QueryOrbitBuilder(query, limits).build();
}

OrbitReport verify_query_orbit_plan(const ApxQueryPlan& query, const QueryOrbitPlan& plan, const OrbitLimits& limits) {
    return QueryOrbitBuilder(query, limits).verify(plan);
}

#ifdef APX_ORBIT_TEST_ACCESS
namespace orbit_test {
void fail_next_allocation_at(OrbitStage stage) noexcept { allocation_fault = stage; }
size_t checked_product(size_t a, size_t b) {
    try {
        return product(a, b);
    } catch (const CapExceeded&) {
        throw std::overflow_error("Orbit allocation size overflow");
    }
}
} // namespace orbit_test
#endif

} // namespace rapidflow_apx
