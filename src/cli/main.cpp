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

int main(int argc, char* argv[]) {
    HarnessOptions opts;
    opts.anchor_mode = AnchorMode::DM_B;

    bool seen_engine = false;
    bool seen_workload = false;
    bool seen_frontier = false;
    bool seen_order_c_memo = false;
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
        if (arg == "--version") {
            std::cout << "RapidFlow-APX v1.0.0-rc.1\n";
            return static_cast<int>(ExitCode::SUCCESS);
        } else if (arg == "--engine") {
            if (seen_engine || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --engine argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            if (std::string_view(argv[++i]) != "m2") {
                std::cerr << "RapidFlow-APX requires the fixed C1 configuration\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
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
        } else if (arg == "--if4-engine") {
            const std::string_view name = i + 1 < argc ? argv[++i] : "";
            if (name != "E2" && name != "E2-OC" && name != "E2-GV" && name != "E2-OC-GV") {
                std::cerr << "Error: --if4-engine must be E2, E2-OC, E2-GV or E2-OC-GV\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.if4_engine = std::string(name);
        } else if (arg == "--order-c-memo") {
            if (seen_order_c_memo || i + 1 >= argc) {
                std::cerr << "Error: Duplicate or missing --order-c-memo argument\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            seen_order_c_memo = true;
            const std::string_view mode = argv[++i];
            if (mode != "off" && mode != "bounded-m5") {
                std::cerr << "Error: --order-c-memo must be off or bounded-m5\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            opts.order_c_memo = mode == "bounded-m5";
        } else if (arg == "--candidate-validation" || arg == "--frontier-order" ||
                   arg == "--anchor-mode" || arg == "--neighbor-mode" || arg == "--nlf-mode") {
            // The owner adapter sends these literal fields as part of its receipt contract.
            bool* seen = &seen_candidate_validation;
            const char* expected = "legacy";
            if (arg == "--frontier-order") {
                seen = &seen_frontier;
            } else if (arg == "--anchor-mode") {
                seen = &seen_anchor_mode;
                expected = "dm-b";
            } else if (arg == "--neighbor-mode") {
                seen = &seen_neighbor_mode;
            } else if (arg == "--nlf-mode") {
                seen = &seen_nlf_mode;
                expected = "none";
            }
            if (*seen || i + 1 >= argc) {
                std::cerr << "Invalid fixed C1 compatibility argument " << arg << "\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            const std::string_view mode = argv[++i];
            if (arg == "--frontier-order" && mode == "order-c") {
                opts.order_c = true;
            } else if (arg == "--nlf-mode" && mode == "residual") {
                opts.nlf_mode = NlfMode::RESIDUAL;
            } else if (mode != expected) {
                std::cerr << "Invalid fixed C1 compatibility argument " << arg << "\n";
                return static_cast<int>(ExitCode::CLI_ARG_ERROR);
            }
            *seen = true;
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
            std::cout << "RapidFlow-APX v1.0.0-rc.1\n"
                      << "  rapidflow-apx --workload INPUT.json --output OUTPUT.json\n"
                      << "  rapidflow-apx -d DATA -q QUERY -u STREAM -k K --output OUTPUT.json\n"
                      << "  rapidflow-apx --manifest MANIFEST [-q QUERY -k K] --output OUTPUT.json\n"
                      << "Use --if3-digest for a digest alongside ordered tuples.\n"
                      << "Standalone research: --frontier-order order-c --order-c-memo <off|bounded-m5>.\n"
                      << "IF-4 uses --resource-policy full --execution-purpose performance and run/case IDs.\n"
                      << "See the release README for binding, resource controls and examples.\n";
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
    if (opts.order_c != seen_order_c_memo) {
        std::cerr << "Error: ORDER-C research requires both --frontier-order order-c and --order-c-memo off|bounded-m5\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    try {
        opts.input_mode = resolve_and_validate_input_mode(opts);
        if (opts.validate_only) {
            opts.anchor_mode = AnchorMode::LEGACY; // No search during input validation.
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
