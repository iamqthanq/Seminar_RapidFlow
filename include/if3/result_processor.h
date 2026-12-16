#ifndef IF3_RESULT_PROCESSOR_H
#define IF3_RESULT_PROCESSOR_H

#include <cstddef>
#include <cstdint>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <vector>

namespace if3 {

inline constexpr std::string_view digest_version = "if3-siphash24-le-v1";

enum class EventKind : uint8_t { entered = 1, exited = 2 };
struct CanonicalEvent {
    EventKind kind;
    std::vector<int64_t> tuple;
};

struct EventHashes {
    uint64_t h1;
    uint64_t h2;
};

struct StepResult {
    uint64_t n_entered{};
    uint64_t n_exited{};
    uint64_t count{};
    uint64_t sum_h1{};
    uint64_t xor_h2{};
};

EventHashes event_hashes(EventKind kind, const std::vector<int64_t>& tuple);
std::string hex64(uint64_t word);

// Low-level accumulator for already injective, canonical, unique events.
// Verifies the shape and counts. Use SharedResultProcessor for untrusted tuples.
class DigestAccumulator {
public:
    explicit DigestAccumulator(size_t arity);
    void add_validated(EventKind kind, const std::vector<int64_t>& tuple);
    void clear() noexcept { result_ = {}; }
    StepResult snapshot() const noexcept { return result_; }

private:
    size_t arity_;
    StepResult result_{};
};

enum class DuplicatePolicy { reject, reconcile_global_events };

class SharedResultProcessor {
public:
    explicit SharedResultProcessor(size_t arity, DuplicatePolicy policy = DuplicatePolicy::reject);
    void begin();
    bool accept(const CanonicalEvent& event);
    StepResult finalize();
    void abort() noexcept;
    void reset();
    const StepResult& result() const;

private:
    enum class State { idle, active, finalized, aborted };
    size_t arity_;
    DuplicatePolicy policy_;
    State state_{State::idle};
    std::optional<DigestAccumulator> active_;
    StepResult result_{};
    std::set<std::pair<EventKind, std::vector<int64_t>>> seen_;
};

struct StepIdentity {
    std::string case_id;
    uint64_t update_index;
    std::string query_id;
    std::string data_namespace;
    size_t arity;
    std::string version;
};

struct PartialStepResult {
    StepIdentity identity;
    std::string partition_id;
    std::string ownership_contract;
    std::optional<StepResult> finalized;
};

// The nonempty contract ID identifies an independently established disjoint
// ownership rule. This function cannot prove set disjointness from summaries.
StepResult checked_digest_merge(const StepIdentity& identity,
                                const std::vector<std::string>& expected_partitions,
                                std::string_view ownership_contract,
                                const std::vector<PartialStepResult>& partials);

// Combines checked stats for already-disjoint sets. Scope and completeness are
// verified by checked_digest_merge when accepting transport envelopes.
StepResult combine_disjoint(const StepResult& left, const StepResult& right);

} // namespace if3

#endif
