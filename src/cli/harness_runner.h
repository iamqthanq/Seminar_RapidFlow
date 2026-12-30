#ifndef RAPIDFLOW_APX_HARNESS_RUNNER_H
#define RAPIDFLOW_APX_HARNESS_RUNNER_H

#include <cstdint>
#include <limits>
#include <optional>
#include <string>

#include "rapidflow_apx/m2_event_engine.h"
#include "rapidflow_apx/nlf_index.h"
#include "rapidflow_apx/streaming_engine.h"

namespace rapidflow_apx {

enum class ExitCode : int {
    SUCCESS = 0,
    CLI_ARG_ERROR = 1,
    INPUT_PARSE_ERROR = 2,
    DOMAIN_REJECTION = 3,
    WORK_BUDGET_EXCEEDED = 4,
    RESOURCE_LIMIT_ERROR = 5,
    STEP_FAILURE = 6,
    IO_ERROR = 7,
    UNCAUGHT_ERROR = 8,
    RESULT_DELIVERY_ERROR = 9
};

enum class ExecutionPurpose {
    CORRECTNESS,
    PERFORMANCE,
    DIAGNOSTIC
};

enum class InputMode {
    UNSPECIFIED,
    LEGACY_JSON,
    RAW_TEXT,
    MANIFEST
};

enum class OrderingPolicy {
    INPUT,
    CANONICAL
};

enum class ResourcePolicy { BOUNDED, FULL };

struct NativeResourceLimits {
    uint64_t max_input_bytes{512ULL * 1024ULL * 1024ULL};
    uint64_t max_line_bytes{16ULL * 1024ULL * 1024ULL};
    uint64_t max_metadata_bytes{64ULL * 1024ULL * 1024ULL};
    uint64_t max_vertices{static_cast<uint64_t>(std::numeric_limits<uint32_t>::max() - 2)};
    uint64_t max_edges{static_cast<uint64_t>(std::numeric_limits<uint32_t>::max() / 2)};
    uint64_t max_query_vertices{256ULL};
    uint64_t max_updates{20000000ULL};
};

enum class MeasurementStage {
    PARSE_START,
    PARSE_END,
    INIT_START,
    GRAPH_INIT_START,
    GRAPH_INIT_END,
    QUERY_PREP_START,
    QUERY_PREP_END,
    ENGINE_INIT_START,
    ENGINE_INIT_END,
    INIT_END,
    PRIMARY_TIMER_START,
    STEP_EXECUTE_START,
    STEP_EXECUTE_END,
    CONSTRUCT_GRAPH_DIAGNOSTICS,
    PRIMARY_TIMER_STOP,
    REPORTING_START,
    REPORTING_END
};

using BoundaryObserverFn = void (*)(MeasurementStage stage, uint64_t step_index, void* ctx);

struct HarnessOptions {
    std::string engine_str{"m2"};
    NlfMode nlf_mode{NlfMode::NONE};
    NeighborMode neighbor_mode{NeighborMode::LEGACY};
    uint64_t max_nlf_memory_mib{DEFAULT_NLF_MEMORY_MIB};
    bool cli_max_nlf_memory_mib_set{false};

    InputMode input_mode{InputMode::UNSPECIFIED};
    std::string workload_path{};
    std::string data_graph_path{};
    std::string query_graph_path{};
    std::string stream_path{};
    std::string manifest_path{};
    bool cli_k_set{false};
    uint32_t cli_k{0};
    OrderingPolicy ordering_policy{OrderingPolicy::INPUT};
    bool explicit_ordering_policy{false};
    bool validate_only{false};
    bool static_frontier = false;
    bool order_c = false;
    bool order_c_memo = false;
    bool fused_validation = false;
    uint64_t fcm_step_limit = FcmWork::default_limit;
    // Internal test harness overrides. The CLI uses the fixed production limits.
    uint64_t order_c_bytes = OrderCScratch::byte_cap;
    uint64_t order_c_init_touches = OrderCScratch::init_cap;
    uint64_t order_c_step_limit = OrderCWork::default_limit;
    std::string if4_engine = "E2";
    AnchorMode anchor_mode{AnchorMode::LEGACY};

    // Set only by a native test entry point. Managed runs cannot inject faults.
    size_t test_fault_step{0};
    std::string test_fault_tag{};
    NativeResourceLimits resource_limits{};
    bool explicit_resource_limits{false};
    bool max_input_bytes_set{false};
    bool max_line_bytes_set{false};
    bool max_metadata_bytes_set{false};
    bool max_updates_set{false};

    ResourcePolicy resource_policy{ResourcePolicy::BOUNDED};
    bool memory_limit_set{false};
    std::optional<uint64_t> memory_limit_mib{};
    bool wall_timeout_set{false};
    std::optional<uint64_t> wall_timeout_seconds{};
    bool cli_work_unlimited{false};

    std::string output_path{};
    bool if3_digest{false};
    std::string if4_run_id;
    std::string if4_case_id;
    std::string if4_binding_path;
    std::string if4_binding_sha256;
    std::optional<uint32_t> if4_step_limit;
    bool cli_max_work_set{false};
    uint64_t cli_max_work{500000};
    bool continue_on_error{false};
    bool profiling_enabled{false};
    bool profile_flag_seen{false};
    std::string profile_output_path{};
    ExecutionPurpose execution_purpose{ExecutionPurpose::CORRECTNESS};
    bool explicit_execution_purpose{false};
    bool apply_process_limits{true};
};

const char* execution_purpose_name(ExecutionPurpose purpose) noexcept;
bool parse_execution_purpose(const std::string& text, ExecutionPurpose& purpose) noexcept;
const char* ordering_policy_name(OrderingPolicy policy) noexcept;
bool parse_ordering_policy(const std::string& text, OrderingPolicy& policy) noexcept;
int run_workload_with_options(
    const HarnessOptions& opts,
    BoundaryObserverFn observer = nullptr,
    void* observer_ctx = nullptr
);

} // namespace rapidflow_apx

#endif // RAPIDFLOW_APX_HARNESS_RUNNER_H
