#ifndef RAPIDFLOW_APX_ENGINE_COUNTERS_H
#define RAPIDFLOW_APX_ENGINE_COUNTERS_H

#include <cstdint>
#include <string>
#include <stdexcept>
#include <limits>
#include <optional>

namespace rapidflow_apx {

class EngineException : public std::runtime_error {
public:
    explicit EngineException(const std::string& msg) : std::runtime_error(msg) {}
};

class WorkBudgetExceededException : public EngineException {
public:
    explicit WorkBudgetExceededException(const std::string& msg) : EngineException(msg) {}
};

class InvariantViolationException : public EngineException {
public:
    explicit InvariantViolationException(const std::string& msg) : EngineException(msg) {}
};

class InvalidThresholdException : public EngineException {
public:
    explicit InvalidThresholdException(const std::string& msg) : EngineException(msg) {}
};

class InvalidQueryException : public EngineException {
public:
    explicit InvalidQueryException(const std::string& msg) : EngineException(msg) {}
};

class FaultInjectedException : public EngineException {
public:
    explicit FaultInjectedException(const std::string& msg) : EngineException(msg) {}
};

// Diagnostic counters saturate only at their representation boundary. Reporting
// distinguishes an exact UINT64_MAX from a value beyond that boundary.
class DiagnosticCounter {
public:
    DiagnosticCounter(uint64_t value = 0) noexcept : value_(value) {}
    operator uint64_t() const noexcept { return value_; }
    bool overflowed() const noexcept { return overflowed_; }

    void operator+=(DiagnosticCounter other) noexcept {
        if (other.overflowed_ || other.value_ > std::numeric_limits<uint64_t>::max() - value_) {
            value_ = std::numeric_limits<uint64_t>::max();
            overflowed_ = true;
        } else {
            value_ += other.value_;
        }
    }

    void operator++() noexcept { *this += 1; }
    void operator++(int) noexcept { ++*this; }

    DiagnosticCounter delta_from(DiagnosticCounter before) const noexcept {
        // A cumulative snapshot that overflowed no longer carries an exact delta.
        if (overflowed_ || before.overflowed_) return *this;
        return value_ - before.value_;
    }

private:
    uint64_t value_;
    bool overflowed_{false};
};

struct EngineCounters {
    // Common event search counters
    DiagnosticCounter anchors_started{};
    DiagnosticCounter dfs_states{};
    DiagnosticCounter candidate_evaluations{};
    DiagnosticCounter candidate_extensions{};
    DiagnosticCounter edge_lookups{};
    DiagnosticCounter vertex_label_checks{};

    // Emission counters
    DiagnosticCounter raw_emissions{};
    DiagnosticCounter unique_emissions{};
    DiagnosticCounter committed_emissions{};
    DiagnosticCounter discarded_emissions{};

    // M1-specific counters
    DiagnosticCounter variants_started{};
    DiagnosticCounter raw_exact_results{};
    DiagnosticCounter missing_set_rejections{};

    // M2-specific counters
    DiagnosticCounter edge_decisions{};
    DiagnosticCounter missing_branches{};
    DiagnosticCounter commitment_checks{};
    DiagnosticCounter commitment_rejections{};

    // NLF-specific counters (P4b-1A)
    DiagnosticCounter nlf_static_checks{};
    DiagnosticCounter nlf_static_pruned{};
    DiagnosticCounter nlf_signature_lookups{};
    DiagnosticCounter nlf_anchor_checks{};
    DiagnosticCounter nlf_anchor_pruned{};
    DiagnosticCounter nlf_index_cell_updates{};
    DiagnosticCounter nlf_index_rollback_cells{};
    DiagnosticCounter nlf_index_initialization_cells{};

    // DFS-local residual NLF operations and actual frequency reads.
    DiagnosticCounter nlf_residual_checks{};
    DiagnosticCounter nlf_residual_pruned{};
    DiagnosticCounter nlf_residual_anchor_checks{};
    DiagnosticCounter nlf_residual_anchor_pruned{};
    DiagnosticCounter nlf_residual_signature_lookups{};
    DiagnosticCounter nlf_residual_missing_commits{};
    DiagnosticCounter nlf_residual_missing_undos{};

    // Successful M2 reusable retrievals, classified by observed capacity change.
    DiagnosticCounter neighbor_buffer_retrieval_calls{};
    DiagnosticCounter neighbor_buffer_growth_calls{};
    DiagnosticCounter neighbor_buffer_no_growth_calls{};

    // MERGE mode retrieval diagnostics (P4b-2B)
    DiagnosticCounter neighbor_merge_retrieval_calls{};
    DiagnosticCounter neighbor_merge_linear_calls{};
    DiagnosticCounter neighbor_merge_fast_path_calls{};
    DiagnosticCounter neighbor_merge_fallback_calls{};

    // Work limit
    DiagnosticCounter work_units{};
    std::optional<uint64_t> max_work{500000};

    void check_work_budget() const {
        if (max_work && (*max_work == 0 || work_units > *max_work)) {
            throw WorkBudgetExceededException(
                "Work budget exceeded: " + std::to_string(work_units) + " > " + std::to_string(*max_work)
            );
        }
    }

    void charge_work(uint64_t units = 1) {
        if (units > std::numeric_limits<uint64_t>::max() - work_units) {
            throw WorkBudgetExceededException("Work counter overflow");
        }
        work_units += units;
        if (max_work && work_units > *max_work) {
            throw WorkBudgetExceededException(
                "Work budget exceeded: " + std::to_string(work_units) + " > " + std::to_string(*max_work)
            );
        }
    }

    void reset_step() noexcept {
        anchors_started = 0;
        dfs_states = 0;
        candidate_evaluations = 0;
        candidate_extensions = 0;
        edge_lookups = 0;
        vertex_label_checks = 0;
        raw_emissions = 0;
        unique_emissions = 0;
        committed_emissions = 0;
        discarded_emissions = 0;
        variants_started = 0;
        raw_exact_results = 0;
        missing_set_rejections = 0;
        edge_decisions = 0;
        missing_branches = 0;
        commitment_checks = 0;
        commitment_rejections = 0;
        nlf_static_checks = 0;
        nlf_static_pruned = 0;
        nlf_signature_lookups = 0;
        nlf_anchor_checks = 0;
        nlf_anchor_pruned = 0;
        nlf_index_cell_updates = 0;
        nlf_index_rollback_cells = 0;
        nlf_index_initialization_cells = 0;
        nlf_residual_checks = 0;
        nlf_residual_pruned = 0;
        nlf_residual_anchor_checks = 0;
        nlf_residual_anchor_pruned = 0;
        nlf_residual_signature_lookups = 0;
        nlf_residual_missing_commits = 0;
        nlf_residual_missing_undos = 0;
        neighbor_buffer_retrieval_calls = 0;
        neighbor_buffer_growth_calls = 0;
        neighbor_buffer_no_growth_calls = 0;
        neighbor_merge_retrieval_calls = 0;
        neighbor_merge_linear_calls = 0;
        neighbor_merge_fast_path_calls = 0;
        neighbor_merge_fallback_calls = 0;
        work_units = 0;
    }

    void accumulate(const EngineCounters& other) noexcept {
        anchors_started += other.anchors_started;
        dfs_states += other.dfs_states;
        candidate_evaluations += other.candidate_evaluations;
        candidate_extensions += other.candidate_extensions;
        edge_lookups += other.edge_lookups;
        vertex_label_checks += other.vertex_label_checks;
        raw_emissions += other.raw_emissions;
        unique_emissions += other.unique_emissions;
        committed_emissions += other.committed_emissions;
        discarded_emissions += other.discarded_emissions;
        variants_started += other.variants_started;
        raw_exact_results += other.raw_exact_results;
        missing_set_rejections += other.missing_set_rejections;
        edge_decisions += other.edge_decisions;
        missing_branches += other.missing_branches;
        commitment_checks += other.commitment_checks;
        commitment_rejections += other.commitment_rejections;
        nlf_static_checks += other.nlf_static_checks;
        nlf_static_pruned += other.nlf_static_pruned;
        nlf_signature_lookups += other.nlf_signature_lookups;
        nlf_anchor_checks += other.nlf_anchor_checks;
        nlf_anchor_pruned += other.nlf_anchor_pruned;
        nlf_index_cell_updates += other.nlf_index_cell_updates;
        nlf_index_rollback_cells += other.nlf_index_rollback_cells;
        nlf_index_initialization_cells += other.nlf_index_initialization_cells;
        nlf_residual_checks += other.nlf_residual_checks;
        nlf_residual_pruned += other.nlf_residual_pruned;
        nlf_residual_anchor_checks += other.nlf_residual_anchor_checks;
        nlf_residual_anchor_pruned += other.nlf_residual_anchor_pruned;
        nlf_residual_signature_lookups += other.nlf_residual_signature_lookups;
        nlf_residual_missing_commits += other.nlf_residual_missing_commits;
        nlf_residual_missing_undos += other.nlf_residual_missing_undos;
        neighbor_buffer_retrieval_calls += other.neighbor_buffer_retrieval_calls;
        neighbor_buffer_growth_calls += other.neighbor_buffer_growth_calls;
        neighbor_buffer_no_growth_calls += other.neighbor_buffer_no_growth_calls;
        neighbor_merge_retrieval_calls += other.neighbor_merge_retrieval_calls;
        neighbor_merge_linear_calls += other.neighbor_merge_linear_calls;
        neighbor_merge_fast_path_calls += other.neighbor_merge_fast_path_calls;
        neighbor_merge_fallback_calls += other.neighbor_merge_fallback_calls;
        work_units += other.work_units;
    }
};

} // namespace rapidflow_apx

#endif // RAPIDFLOW_APX_ENGINE_COUNTERS_H
