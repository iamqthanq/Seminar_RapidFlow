#include <algorithm>
#include <charconv>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

#include "harness_runner.h"
#include "native_input.h"
#include "p4b_tests.h"
#include "rapidflow_apx/m2_event_engine.h"
#include "rapidflow_apx/query_plan.h"
#include "rapidflow_apx/streaming_engine.h"

using namespace rapidflow_apx;

static bool parse_positive_uint64_exact(const std::string& s, uint64_t& out, std::string& err) {
    if (s.empty()) {
        err = "Empty numeric string";
        return false;
    }
    for (char c : s) {
        if (c < '0' || c > '9') {
            err = "Invalid character in integer: '" + std::string(1, c) + "'";
            return false;
        }
    }
    const char* start = s.data();
    const char* end = s.data() + s.size();
    auto res = std::from_chars(start, end, out);
    if (res.ec != std::errc{} || res.ptr != end) {
        err = "Failed to parse unsigned integer or overflow";
        return false;
    }
    if (out == 0) {
        err = "Value must be strictly positive (got 0)";
        return false;
    }
    return true;
}

static bool parse_nonneg_uint32_exact(const std::string& s, uint32_t& out, std::string& err) {
    if (s.empty()) {
        err = "Empty integer string";
        return false;
    }
    for (char c : s) {
        if (c < '0' || c > '9') {
            err = "Invalid character in nonnegative uint32: '" + std::string(1, c) + "'";
            return false;
        }
    }
    uint64_t tmp = 0;
    const char* start = s.data();
    const char* end = s.data() + s.size();
    auto res = std::from_chars(start, end, tmp);
    if (res.ec != std::errc{} || res.ptr != end || tmp > std::numeric_limits<uint32_t>::max()) {
        err = "Failed to parse uint32 or overflow";
        return false;
    }
    out = static_cast<uint32_t>(tmp);
    return true;
}

static int run_native_empty_frontier_test() {
    std::cout << "Running native empty-frontier invariant witness test...\n";
    try {
        ApxQueryPlan qp;
        std::vector<uint32_t> v_labels = {0, 0, 0, 0};
        std::vector<QueryEdge> q_edges = {
            {0, 1, 0}, {0, 2, 0}, {1, 2, 0}, {1, 3, 0}, {2, 3, 0}
        };
        std::vector<uint32_t> can_order = {0, 1, 2, 3};
        qp.build(4, v_labels, q_edges, can_order, 1);

        if (qp.get_k() != 1 || qp.get_lambda() != 2) {
            std::cerr << "FAILED: Diamond query plan build error\n";
            return 1;
        }

        std::vector<uint32_t> mapping_pos(4, ApxM2EventEngine::UNASSIGNED);
        mapping_pos[0] = 10;
        mapping_pos[1] = 20;
        std::vector<EdgeCommitment> status_pos(5, EdgeCommitment::UNKNOWN);
        status_pos[0] = EdgeCommitment::PRESENT;

        int pos_edge = ApxM2EventEngine::find_frontier_edge(mapping_pos, status_pos, 0, 2, qp);
        if (pos_edge < 0 || pos_edge >= 5) {
            std::cerr << "FAILED: Positive control returned invalid frontier edge: " << pos_edge << "\n";
            return 1;
        }

        std::vector<uint32_t> mapping_neg(4, ApxM2EventEngine::UNASSIGNED);
        mapping_neg[0] = 10;
        mapping_neg[1] = 20;
        std::vector<EdgeCommitment> status_neg(5, EdgeCommitment::MISSING);
        status_neg[0] = EdgeCommitment::PRESENT;

        bool threw_invariant = false;
        try {
            ApxM2EventEngine::find_frontier_edge(mapping_neg, status_neg, 1, 2, qp);
        } catch (const InvariantViolationException& ex) {
            threw_invariant = true;
            std::string msg = ex.what();
            if (msg.find("M2 invariant violation: empty frontier while unmapped vertices remain") == std::string::npos) {
                std::cerr << "FAILED: Exception message unexpected: " << msg << "\n";
                return 1;
            }
        }

        if (!threw_invariant) {
            std::cerr << "FAILED: Negative control did NOT throw InvariantViolationException!\n";
            return 1;
        }

        if (qp.get_vertices_count() != 4 || qp.get_edges_count() != 5 || qp.get_k() != 1 || qp.get_lambda() != 2) {
            std::cerr << "FAILED: Query plan state corrupted after seam test\n";
            return 1;
        }

        std::cout << "{\"test\": \"native_empty_frontier_invariant\", \"status\": \"PASS\", \"positive_control\": \"PASS\", \"negative_control\": \"PASS\", \"state_integrity\": \"PASS\"}\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "FAILED: Unexpected exception: " << e.what() << "\n";
        return 1;
    }
}

static bool parse_nlf_mode_cli(const std::string& text, NlfMode& mode) noexcept {
    if (text == "none") {
        mode = NlfMode::NONE;
        return true;
    }
    if (text == "static") {
        mode = NlfMode::STATIC;
        return true;
    }
    if (text == "residual") {
        mode = NlfMode::RESIDUAL;
        return true;
    }
    return false;
}

int main(int argc, char* argv[]) {
    HarnessOptions opts;

    bool seen_engine = false;
    bool seen_workload = false;
    bool seen_frontier = false;
    bool seen_candidate_validation = false;
    bool seen_anchor_mode = false;
    bool seen_data_graph = false;
    bool seen_query_graph = false;
    bool seen_stream = false;
    bool seen_manifest = false;
    bool seen_k = false;
    bool seen_ordering_policy = false;
    bool seen_output = false;
    bool seen_profile_output = false;
    bool seen_max_work = false;
    bool seen_nlf_mode = false;
    bool seen_neighbor_mode = false;
    bool seen_max_nlf_memory_mib = false;
    bool seen_execution_purpose = false;
    bool seen_policy = false;
    bool seen_max_vertices = false;
    bool seen_max_edges = false;
    bool seen_max_query_vertices = false;

    bool repeated_recovery_flag = false;
    bool seen_explicit_profile = false;
    bool repeated_profile_flag = false;
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        if (arg == "--test-empty-frontier") {
            return run_native_empty_frontier_test();
        } else if (arg == "--test-p4b-neighbor") {
            return run_neighbor_buffer_tests(i + 1 < argc ? argv[i + 1] : "graph");
        } else if (arg == "--test-p4b-residual") {
            return run_residual_native_tests(i + 1 < argc ? argv[i + 1] : "numeric");
        } else if (arg == "--test-p4b-measurement") {
            return run_measurement_seam_tests();
        } else if (arg == "--test-p4b") {
            std::string suite = "all";
            if (i + 1 < argc && argv[i + 1][0] != '-') {
                suite = argv[++i];
            }
            return run_p4b_native_tests(suite.c_str());
        } else if (arg == "--engine") {
            if (seen_engine || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --engine argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.engine_str = argv[++i];
            seen_engine = true;
        } else if (arg == "--workload") {
            if (seen_workload || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --workload argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.workload_path = argv[++i];
            seen_workload = true;
        } else if (arg == "--data-graph" || arg == "-d") {
            if (seen_data_graph || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --data-graph / -d argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.data_graph_path = argv[++i];
            seen_data_graph = true;
        } else if (arg == "--query-graph" || arg == "-q") {
            if (seen_query_graph || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --query-graph / -q argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.query_graph_path = argv[++i];
            seen_query_graph = true;
        } else if (arg == "--stream" || arg == "-u") {
            if (seen_stream || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --stream / -u argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.stream_path = argv[++i];
            seen_stream = true;
        } else if (arg == "--manifest") {
            if (seen_manifest || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --manifest argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.manifest_path = argv[++i];
            seen_manifest = true;
        } else if (arg == "--k" || arg == "-k") {
            if (seen_k || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --k / -k argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            std::string parse_err;
            if (!parse_nonneg_uint32_exact(argv[++i], opts.cli_k, parse_err)) {
                std::cerr << "Error: Invalid --k / -k argument: " << parse_err << "\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.cli_k_set = true;
            seen_k = true;
        } else if (arg == "--ordering-policy") {
            if (seen_ordering_policy || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --ordering-policy argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            const std::string pol = argv[++i];
            if (!parse_ordering_policy(pol, opts.ordering_policy)) {
                std::cerr << "Error: Invalid --ordering-policy '" << pol << "'. Must be 'input' or 'canonical'.\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.explicit_ordering_policy = true;
            seen_ordering_policy = true;
        } else if (arg == "--validate-only") {
            if (opts.validate_only) {
                std::cerr << "Error: Duplicate --validate-only argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.validate_only = true;
        } else if (arg == "--test-raw-update-fault") {
            if (!opts.test_fault_tag.empty() || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing test fault specification\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            const std::string spec = argv[++i];
            const auto separator = spec.find(':');
            uint32_t step = 0;
            std::string parse_error;
            if (separator == std::string::npos
                || !parse_nonneg_uint32_exact(spec.substr(0, separator), step, parse_error)
                || spec.substr(separator + 1) != "AFTER_MUTATION") {
                std::cerr << "Error: Expected test fault STEP:AFTER_MUTATION\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.test_fault_step = step;
            opts.test_fault_tag = "AFTER_MUTATION";
        } else if (arg == "--if3-digest") {
            if (opts.if3_digest) return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            opts.if3_digest = true;
        } else if (arg == "--if4-run-id" || arg == "--if4-case-id" ||
                   arg == "--if4-binding" || arg == "--if4-binding-sha256") {
            auto& value = arg == "--if4-run-id" ? opts.if4_run_id :
                arg == "--if4-case-id" ? opts.if4_case_id :
                arg == "--if4-binding" ? opts.if4_binding_path : opts.if4_binding_sha256;
            if (!value.empty() || i + 1 >= argc || !argv[i + 1][0] || std::string_view(argv[i + 1]).substr(0, 2) == "--") {
                std::cerr << "Error: invalid or duplicate " << arg << '\n';
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            value = argv[++i];
        } else if (arg == "--step-limit") {
            uint32_t limit = 0;
            std::string error;
            if (opts.if4_step_limit || i + 1 >= argc ||
                !parse_nonneg_uint32_exact(argv[++i], limit, error) || limit == 0) {
                std::cerr << "Error: --step-limit requires one positive integer\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.if4_step_limit = limit;
        } else if (arg == "--output") {
            if (seen_output || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --output argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.output_path = argv[++i];
            seen_output = true;
        } else if (arg == "--resource-policy") {
            if (seen_policy || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --resource-policy argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            seen_policy = true;
            const std::string value = argv[++i];
            if (value == "full") {
                opts.resource_policy = ResourcePolicy::FULL;
            } else if (value != "bounded") {
                std::cerr << "Error: --resource-policy must be bounded or full\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
        } else if (arg == "--memory-limit-mib" || arg == "--wall-timeout-seconds" || arg == "--max-work") {
            const bool memory = arg == "--memory-limit-mib";
            const bool timeout = arg == "--wall-timeout-seconds";
            bool& seen = memory ? opts.memory_limit_set : (timeout ? opts.wall_timeout_set : seen_max_work);
            if (seen || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing " << arg << " argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            seen = true;
            const std::string value = argv[++i];
            if (value == (timeout ? "none" : "unlimited")) {
                if (!memory && !timeout) opts.cli_work_unlimited = true;
                continue;
            }
            uint64_t finite = 0;
            std::string parse_err;
            if (!parse_positive_uint64_exact(value, finite, parse_err)) {
                std::cerr << "Error: Invalid " << arg << ": " << parse_err << "\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            if (memory) {
                opts.memory_limit_mib = finite;
            } else if (timeout) {
                opts.wall_timeout_seconds = finite;
            } else {
                opts.cli_max_work = finite;
                opts.cli_max_work_set = true;
            }
        } else if (arg == "--max-input-bytes" || arg == "--max-line-bytes" || arg == "--max-metadata-bytes" ||
                   arg == "--max-vertices" || arg == "--max-edges" || arg == "--max-query-vertices" ||
                   arg == "--max-updates") {
            opts.explicit_resource_limits = true;
            if (i + 1 >= argc) {
                std::cerr << "Error: Missing value for " << arg << "\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            std::string parse_err;
            uint64_t val = 0;
            if (!parse_positive_uint64_exact(argv[++i], val, parse_err)) {
                std::cerr << "Error: Invalid " << arg << ": " << parse_err << "\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            if (arg == "--max-input-bytes") {
                if (opts.max_input_bytes_set) { std::cerr << "Error: Duplicate --max-input-bytes\n"; return static_cast<int>(ExitCode::CLI_ARG_ERROR); }
                opts.max_input_bytes_set = true;
                opts.resource_limits.max_input_bytes = val;
            } else if (arg == "--max-line-bytes") {
                if (opts.max_line_bytes_set) { std::cerr << "Error: Duplicate --max-line-bytes\n"; return static_cast<int>(ExitCode::CLI_ARG_ERROR); }
                opts.max_line_bytes_set = true;
                opts.resource_limits.max_line_bytes = val;
            } else if (arg == "--max-metadata-bytes") {
                if (opts.max_metadata_bytes_set) { std::cerr << "Error: Duplicate --max-metadata-bytes\n"; return static_cast<int>(ExitCode::CLI_ARG_ERROR); }
                opts.max_metadata_bytes_set = true;
                opts.resource_limits.max_metadata_bytes = val;
            } else if (arg == "--max-vertices") {
                if (seen_max_vertices) { std::cerr << "Error: Duplicate --max-vertices\n"; return static_cast<int>(ExitCode::CLI_ARG_ERROR); }
                seen_max_vertices = true;
                opts.resource_limits.max_vertices = val;
            } else if (arg == "--max-edges") {
                if (seen_max_edges) { std::cerr << "Error: Duplicate --max-edges\n"; return static_cast<int>(ExitCode::CLI_ARG_ERROR); }
                seen_max_edges = true;
                opts.resource_limits.max_edges = val;
            } else if (arg == "--max-query-vertices") {
                if (seen_max_query_vertices) { std::cerr << "Error: Duplicate --max-query-vertices\n"; return static_cast<int>(ExitCode::CLI_ARG_ERROR); }
                seen_max_query_vertices = true;
                opts.resource_limits.max_query_vertices = val;
            } else {
                if (opts.max_updates_set) { std::cerr << "Error: Duplicate --max-updates\n"; return static_cast<int>(ExitCode::CLI_ARG_ERROR); }
                opts.max_updates_set = true;
                opts.resource_limits.max_updates = val;
            }
        } else if (arg == "--continue-on-error") {
            // Legacy CLI accepted repeated flags. Validate Graph's CLI after mode resolution.
            repeated_recovery_flag |= opts.continue_on_error;
            opts.continue_on_error = true;
        } else if (arg == "--candidate-validation") {
            if (seen_candidate_validation || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --candidate-validation argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            seen_candidate_validation = true;
            const std::string_view mode = argv[++i];
            if (mode != "legacy" && mode != "fused") {
                std::cerr << "Error: --candidate-validation must be legacy or fused\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.fused_validation = mode == "fused";
        } else if (arg == "--frontier-order") {
            if (seen_frontier || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --frontier-order argument\n";
                return 1;
            }
            seen_frontier = true;
            const std::string_view mode = argv[++i];
            if (mode != "legacy" && mode != "static" && mode != "order-c" && mode != "order-h") {
                std::cerr << "Error: --frontier-order must be legacy, static, order-c or order-h\n";
                return 1;
            }
            opts.static_frontier = mode == "static";
            opts.order_c = mode == "order-c";
            opts.order_h = mode == "order-h";
        } else if (arg == "--anchor-mode") {
            if (seen_anchor_mode || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --anchor-mode argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            seen_anchor_mode = true;
            std::string mode = argv[++i];
            if (mode == "legacy") opts.anchor_mode = AnchorMode::LEGACY;
            else if (mode == "dm-b") opts.anchor_mode = AnchorMode::DM_B;
            else {
                std::cerr << "Error: --anchor-mode must be legacy or dm-b\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
        } else if (arg == "--neighbor-mode") {
            if (seen_neighbor_mode) {
                std::cerr << "Error: Duplicate --neighbor-mode argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            if (i + 1 >= argc) {
                std::cerr << "Error: Missing --neighbor-mode argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            seen_neighbor_mode = true;
            const std::string mode = argv[++i];
            if (mode == "buffer") opts.neighbor_mode = NeighborMode::BUFFER;
            else if (mode == "merge") opts.neighbor_mode = NeighborMode::MERGE;
            else if (mode == "legacy") opts.neighbor_mode = NeighborMode::LEGACY;
            else {
                std::cerr << "Error: Invalid --neighbor-mode '" << mode << "'. Must be 'legacy', 'buffer', or 'merge'.\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
        } else if (arg == "--nlf-mode") {
            if (seen_nlf_mode) {
                std::cerr << "Error: Duplicate --nlf-mode argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            if (i + 1 >= argc) {
                std::cerr << "Error: Missing --nlf-mode argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            seen_nlf_mode = true;
            const std::string mode_text = argv[++i];
            if (!parse_nlf_mode_cli(mode_text, opts.nlf_mode)) {
                std::cerr << "Error: Invalid --nlf-mode '" << mode_text << "'. Must be 'none', 'static' or 'residual'.\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
        } else if (arg == "--max-nlf-memory-mib") {
            if (seen_max_nlf_memory_mib) {
                std::cerr << "Error: Duplicate --max-nlf-memory-mib argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            if (i + 1 >= argc) {
                std::cerr << "Error: Missing --max-nlf-memory-mib argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            seen_max_nlf_memory_mib = true;
            std::string parse_err;
            uint64_t val = 0;
            if (!parse_positive_uint64_exact(argv[++i], val, parse_err)) {
                std::cerr << "Error: Invalid --max-nlf-memory-mib: " << parse_err << "\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            if (val > MAX_NLF_MEMORY_MIB) {
                std::cerr << "Error: Invalid --max-nlf-memory-mib: value " << val << " exceeds maximum serializable memory limit\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.max_nlf_memory_mib = val;
            opts.cli_max_nlf_memory_mib_set = true;
        } else if (arg == "--execution-purpose") {
            if (seen_execution_purpose || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --execution-purpose argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            seen_execution_purpose = true;
            opts.explicit_execution_purpose = true;
            const std::string ptxt = argv[++i];
            if (!parse_execution_purpose(ptxt, opts.execution_purpose)) {
                std::cerr << "Error: Invalid --execution-purpose '" << ptxt << "'. Must be 'correctness', 'performance', or 'diagnostic'.\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
        } else if (arg == "--profile") {
            repeated_profile_flag |= seen_explicit_profile;
            seen_explicit_profile = true;
            opts.profiling_enabled = true;
            opts.profile_flag_seen = true;
        } else if (arg == "--profile-output") {
            if (seen_profile_output || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing argument for --profile-output\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.profile_output_path = argv[++i];
            opts.profiling_enabled = true;
            opts.profile_flag_seen = true;
            seen_profile_output = true;
        } else if (arg == "--help" || arg == "-h") {
            std::cout << "Usage:\n"
                      << "  rapidflow_apx_native --engine <m1|m2> --workload <INPUT.json> --output <OUTPUT.json> [OPTIONS]\n"
                      << "  rapidflow_apx_native --engine <m1|m2> -d <data.graph> -q <query.graph> -u <stream.update> -k <INT> --output <OUTPUT.json> [OPTIONS]\n"
                      << "  rapidflow_apx_native --engine <m1|m2> --manifest <manifest.json> [-q <query.graph> -k <INT>] --output <OUTPUT.json> [OPTIONS]\n"
                      << "Options: [--ordering-policy <input|canonical>] [--validate-only] "
                      << "[--execution-purpose <correctness|performance|diagnostic>] [--resource-policy <bounded|full>] "
                      << "[--if3-digest | --if4-run-id ID --if4-case-id DATA__Q__kN [--step-limit N]] "
                      << "[--memory-limit-mib <N|unlimited>] [--wall-timeout-seconds <N|none>] "
                      << "[--max-work <N|unlimited>] [--continue-on-error] [--nlf-mode <none|static|residual>] "
                      << "[--anchor-mode <legacy|dm-b>] [--frontier-order <legacy|static|order-c|order-h>] [--candidate-validation <legacy|fused>] [--neighbor-mode <legacy|buffer|merge>] [--max-nlf-memory-mib <MiB>] [--profile] [--profile-output <FILE>] "
                      << "[--max-input-bytes <N>] [--max-line-bytes <N>] [--max-metadata-bytes <N>] [--max-vertices <N>] [--max-edges <N>] [--max-query-vertices <N>] [--max-updates <N>]\n";
            std::cout << "bounded (default): 512 MiB address space, 30 s timeout (1..60), 500000 work cap.\n"
                      << "full: no added memory, timer or canonical work cap unless requested; inherited OS\n"
                      << "and explicit workload limits still apply. Memory options and unlimited/none require full.\n";
            return static_cast<int>(ExitCode::SUCCESS);
        } else {
            std::cerr << "Error: Unknown or unsupported option: " << arg << "\n";
            return static_cast<int>(ExitCode::CLI_ARG_ERROR);
        }
    }

    if (!seen_output) {
        std::cerr << "Error: --output is required.\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    try {
        opts.input_mode = resolve_and_validate_input_mode(opts);
        if (!opts.test_fault_tag.empty() && (opts.input_mode != InputMode::RAW_TEXT || opts.validate_only)) {
            throw NativeCliConflictException("Test fault requires raw matching input");
        }
        if (opts.input_mode != InputMode::LEGACY_JSON && (repeated_recovery_flag || repeated_profile_flag)) {
            throw NativeCliConflictException(repeated_recovery_flag
                ? "Duplicate --continue-on-error argument" : "Duplicate --profile argument");
        }
    } catch (const NativeCliConflictException& ex) {
        std::cerr << "Error: " << ex.what() << "\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }

    return run_workload_with_options(opts);
}
