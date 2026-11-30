#ifndef RAPIDFLOW_APX_NATIVE_INPUT_H
#define RAPIDFLOW_APX_NATIVE_INPUT_H

#include <cstdint>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include "harness_runner.h"
#include "rapidflow_apx/json_mini.h"
#include "rapidflow_apx/query_plan.h"
#include "rapidflow_apx/typed_codec.h"

namespace rapidflow_apx {

class NativeIoException : public std::runtime_error {
public:
    explicit NativeIoException(const std::string& msg) : std::runtime_error(msg) {}
};

class NativeResourceLimitException : public std::runtime_error {
public:
    explicit NativeResourceLimitException(const std::string& msg) : std::runtime_error(msg) {}
};

class NativeCliConflictException : public std::runtime_error {
public:
    explicit NativeCliConflictException(const std::string& msg) : std::runtime_error(msg) {}
};

struct CommonUpdateRecord {
    UpdateOp op{UpdateOp::INSERT};
    int64_t ext_u{0};
    int64_t ext_v{0};
    TypedLabel label{};
};

struct InputProvenance {
    std::string input_format{"legacy_json"};
    std::string data_graph_sha256{};
    std::string query_graph_sha256{};
    std::string stream_sha256{};
    std::string codec_sha256{};
    std::string manifest_sha256{};
    std::string manifest_schema{};
    std::string codec_schema{};
    std::string storage_mode{};
    std::string dataset_id{};
    bool has_codec{false};
    bool has_manifest{false};
    bool numeric_preserved{false};
    bool archival_layout_verified{false};
    bool has_expected_lambda{false};
    uint32_t expected_lambda{0};
    bool has_expected_peak_edges{false};
    uint64_t expected_peak_edges{0};
    bool peak_edges_checked{false};
};

struct CommonWorkloadInput {
    OrderingPolicy ordering_policy{OrderingPolicy::INPUT};
    std::string case_id{"UNKNOWN"};
    uint32_t k{0};
    bool continue_on_error{false};
    bool workload_max_work_set{false};
    uint64_t workload_max_work{500000ULL};

    InputProvenance provenance{};
    ApxTypedCodec codec{};

    uint32_t num_q_vertices{0};
    std::vector<uint32_t> q_dense_vlabels{};
    std::vector<QueryEdge> q_dense_edges{};

    std::vector<std::pair<uint32_t, uint32_t>> base_vertices{};
    std::vector<std::tuple<uint32_t, uint32_t, uint32_t>> base_edges{};

    std::vector<CommonUpdateRecord> updates{};
};

// Strict JSON object parser rejecting duplicate object keys at all depths (used only for metadata/codec boundaries).
json::Value parse_json_strict_unique(const std::string& src, const std::string& context);

// Resolve effective mode & verify mutual exclusion / path aliasing before IO or output creation.
InputMode resolve_and_validate_input_mode(const HarnessOptions& opts);
NativeResourceLimits resolve_native_admission(const HarnessOptions& opts);

// Native adapters produce the same compact graph setup used by the legacy harness.
CommonWorkloadInput load_raw_text_workload(const HarnessOptions& opts);
CommonWorkloadInput load_manifest_workload(const HarnessOptions& opts);

// Dispatches strictly by opts.input_mode / resolved mode.
CommonWorkloadInput load_common_workload_input(const HarnessOptions& opts);

} // namespace rapidflow_apx

#endif // RAPIDFLOW_APX_NATIVE_INPUT_H
