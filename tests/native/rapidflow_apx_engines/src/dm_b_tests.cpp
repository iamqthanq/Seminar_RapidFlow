#include "harness_runner.h"

#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <type_traits>

using namespace rapidflow_apx;

static_assert(!std::is_copy_constructible_v<ApxStreamingEngine>);
static_assert(!std::is_copy_assignable_v<ApxStreamingEngine>);
static_assert(!std::is_move_constructible_v<ApxStreamingEngine>);
static_assert(!std::is_move_assignable_v<ApxStreamingEngine>);

#ifdef APX_DM_B_TEST_ACCESS
int run_dm_b_fault_tests(int argc, char** argv);
#endif

int main(int argc, char** argv) {
#ifdef APX_DM_B_TEST_ACCESS
    return run_dm_b_fault_tests(argc, argv);
#else
    (void)argc;
    (void)argv;
    const auto invalid = [](const char* name, const auto& change) {
        HarnessOptions opts;
        opts.output_path = "must-not-be-created.json";
        opts.workload_path = "nonexistent.json";
        opts.engine_str = "m2";
        opts.anchor_mode = AnchorMode::DM_B;
        change(opts);
        const bool rejected = run_workload_with_options(opts) == static_cast<int>(ExitCode::CLI_ARG_ERROR);
        if (!rejected || std::filesystem::exists(opts.output_path)) {
            std::cerr << "FAIL direct " << name << '\n';
            return false;
        }
        std::cout << "PASS direct " << name << '\n';
        return true;
    };
    if (!(invalid("unknown_anchor", [](auto& o) { o.anchor_mode = static_cast<AnchorMode>(255); }) &&
          invalid("m1", [](auto& o) { o.engine_str = "m1"; }) &&
          invalid("static", [](auto& o) { o.nlf_mode = NlfMode::STATIC; }) &&
          invalid("residual", [](auto& o) { o.nlf_mode = NlfMode::RESIDUAL; }) &&
          invalid("buffer", [](auto& o) { o.neighbor_mode = NeighborMode::BUFFER; }) &&
          invalid("merge", [](auto& o) { o.neighbor_mode = NeighborMode::MERGE; }) &&
          invalid("validate_only", [](auto& o) { o.validate_only = true; }))) {
        return EXIT_FAILURE;
    }
    return EXIT_SUCCESS;
#endif
}
