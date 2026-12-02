#ifndef RAPIDFLOW_APX_AUTHORITATIVE_GRAPH_H
#define RAPIDFLOW_APX_AUTHORITATIVE_GRAPH_H

#include <cstdint>
#include <vector>
#include <tuple>
#include <memory>
#include <unordered_map>
#include <unordered_set>
#include <algorithm>
#include <stdexcept>
#include <limits>

// Genuine upstream RapidFlow headers
#include "graph/graph.h"
#include "utility/relation/global_edge_view.h"

namespace rapidflow_apx {

struct EngineCounters;
struct OrderCWork;

struct EdgeLookupResult {
    bool exists{false};
    uint32_t label{0};
};

struct GraphOverlayCheckpoint {
    GlobalEdgeView fwd_overlay;
    GlobalEdgeView rev_overlay;
    std::unordered_map<uint64_t, uint32_t> overlay_labels;
    std::unordered_set<uint64_t> tombstones;
    uint32_t dynamic_edge_count{0};
    uint32_t current_edges_count{0};
};

#ifdef APX_NEIGHBOR_TEST_TRACE
enum class MergeFaultHook {
    NONE,
    FAIL_AFTER_FIRST_EMISSION,
    FAIL_DURING_FALLBACK,
    FAIL_DURING_FAST_PATH
};
#endif

// Forward declaration of test access adapter (unconditional for C++ ODR consistency)
struct ApxAuthoritativeGraphTestAccess;

class ApxAuthoritativeGraph {
public:
    // Friend declaration (unconditional: guarantees identical class definition across all TUs)
    friend struct ApxAuthoritativeGraphTestAccess;

#ifdef APX_NEIGHBOR_TEST_TRACE
    static void set_merge_fault_hook(MergeFaultHook hook);
    static MergeFaultHook get_merge_fault_hook();
#endif
    ApxAuthoritativeGraph();
    ~ApxAuthoritativeGraph();

    // Non-copyable, movable
    ApxAuthoritativeGraph(const ApxAuthoritativeGraph&) = delete;
    ApxAuthoritativeGraph& operator=(const ApxAuthoritativeGraph&) = delete;
    ApxAuthoritativeGraph(ApxAuthoritativeGraph&&) noexcept;
    ApxAuthoritativeGraph& operator=(ApxAuthoritativeGraph&&) noexcept;

    // Baseline Ingestion via genuine RapidFlow CSR with strict validation
    void load_baseline(
        const std::vector<std::pair<uint32_t, uint32_t>>& vertices,
        const std::vector<std::tuple<uint32_t, uint32_t, uint32_t>>& edges
    );

    // Pristine initial state check (for authoritative G0 NLF initialization)
    bool is_pristine_initial_state() const noexcept {
        return overlay_labels_.empty() && tombstones_.empty() && dynamic_edge_count_ == 0;
    }

    // Topological & Label Queries
    bool has_vertex(uint32_t u) const;
    uint32_t get_vertex_label(uint32_t u) const;
    bool has_edge(uint32_t u, uint32_t v) const;
    EdgeLookupResult get_edge_label(uint32_t u, uint32_t v) const;
    std::vector<uint32_t> get_neighbors(uint32_t u) const;

    // Replace out with the sorted unique effective neighbor IDs, retaining
    // its capacity. On allocation failure the partial output must be discarded.
    void get_neighbors_into(uint32_t u, std::vector<uint32_t>& out) const;

    // Replace out with the sorted unique effective neighbor IDs using a linear
    // 2-way sorted merge of base and overlay adjacencies, with safe fast paths
    // and guarded fallback to collect/sort/unique upon ordering violations.
    void get_neighbors_merged_into(
        uint32_t u,
        std::vector<uint32_t>& out,
        EngineCounters* counters = nullptr
    ) const;

    uint32_t get_degree(uint32_t u) const;
    uint32_t get_effective_degree_count_only(uint32_t u, OrderCWork* work = nullptr) const;
    uint32_t get_vertices_count() const;
    uint32_t get_edges_count() const;

    // Direct access to underlying CSR for read-only inspections
    const Graph* get_base_graph() const;

    // Overlay & Tombstone Inspection (for differential graph-state verification)
    bool is_in_tombstones(uint32_t u, uint32_t v) const {
        if (!has_vertex(u) || !has_vertex(v) || u == v) return false;
        uint64_t key = make_edge_key(u, v);
        return tombstones_.find(key) != tombstones_.end();
    }
    bool is_in_overlay(uint32_t u, uint32_t v) const {
        if (!has_vertex(u) || !has_vertex(v) || u == v) return false;
        uint64_t key = make_edge_key(u, v);
        return overlay_labels_.find(key) != overlay_labels_.end();
    }

    // Mutable Overlay Operations (Called by TransactionManager)
    bool apply_insert(uint32_t u, uint32_t v, uint32_t label, bool simulate_rev_fail = false);
    bool apply_delete(uint32_t u, uint32_t v, uint32_t label);

    // Transaction Management with Zero-Allocation Rollback (noexcept)
    void begin_transaction() noexcept;
    void commit_transaction() noexcept;
    void rollback_transaction() noexcept;

    // Snapshot / Checkpoint for Compatibility
    GraphOverlayCheckpoint create_checkpoint() const;
    void restore_checkpoint(const GraphOverlayCheckpoint& cp);

    static inline uint64_t make_edge_key(uint32_t u, uint32_t v) {
        uint32_t mn = std::min(u, v);
        uint32_t mx = std::max(u, v);
        return (static_cast<uint64_t>(mn) << 32) | static_cast<uint64_t>(mx);
    }

private:
    // Helper for linear sorted neighbor merging, accessible for direct testing via ApxAuthoritativeGraphTestAccess.
    void merge_neighbor_ranges(
        uint32_t u,
        const uint32_t* base_nbrs,
        uint32_t base_count,
        const uint32_t* overlay_nbrs,
        uint32_t overlay_count,
        std::vector<uint32_t>& out,
        EngineCounters* counters = nullptr
    ) const;

    enum class TxOpType { NONE, INSERT, DELETE };
    struct TxRecord {
        TxOpType op{TxOpType::NONE};
        uint32_t u{0};
        uint32_t v{0};
        uint32_t label{0};
        uint64_t key{0};
        bool was_in_tombstones{false};
        bool was_in_overlay{false};
        bool fwd_uv_inserted{false};
        bool fwd_vu_inserted{false};
        bool rev_vu_inserted{false};
        bool rev_uv_inserted{false};
        bool overlay_label_inserted{false};
    };

    std::unique_ptr<Graph> base_graph_;
    std::unordered_map<uint64_t, uint32_t> base_edge_labels_;
    std::vector<uint32_t> vertex_labels_;

    GlobalEdgeView fwd_overlay_;
    GlobalEdgeView rev_overlay_;
    std::unordered_map<uint64_t, uint32_t> overlay_labels_;
    std::unordered_set<uint64_t> tombstones_;

    uint32_t dynamic_edge_count_{0};
    uint32_t current_edges_count_{0};
    uint32_t vertices_count_{0};

    // Active transaction state
    bool in_tx_{false};
    TxRecord tx_record_{};

    bool is_key_tentatively_deleted(uint64_t key) const noexcept {
        return in_tx_ && tx_record_.op == TxOpType::DELETE && tx_record_.key == key;
    }

    bool has_tentative_overlay_delete(uint32_t u) const noexcept {
        return in_tx_ && tx_record_.op == TxOpType::DELETE && tx_record_.was_in_overlay
            && (tx_record_.u == u || tx_record_.v == u);
    }
};

#ifdef APX_TEST_ACCESS
struct ApxAuthoritativeGraphTestAccess {
    static void merge_neighbor_ranges(
        const ApxAuthoritativeGraph& graph,
        uint32_t u,
        const uint32_t* base_nbrs,
        uint32_t base_count,
        const uint32_t* overlay_nbrs,
        uint32_t overlay_count,
        std::vector<uint32_t>& out,
        EngineCounters* counters = nullptr
    ) {
        graph.merge_neighbor_ranges(u, base_nbrs, base_count, overlay_nbrs, overlay_count, out, counters);
    }
};
#endif

} // namespace rapidflow_apx

#endif // RAPIDFLOW_APX_AUTHORITATIVE_GRAPH_H
