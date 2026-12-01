#include "harness_runner.h"

#include <cstdlib>
#include <iostream>
#include <stdexcept>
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
    HarnessOptions opts;
    opts.output_path = "must-not-be-created.json";
    opts.workload_path = "nonexistent.json";
    opts.engine_str = "m2";
    opts.anchor_mode = static_cast<AnchorMode>(255);
    if (run_workload_with_options(opts) != static_cast<int>(ExitCode::CLI_ARG_ERROR)) return EXIT_FAILURE;
    opts.anchor_mode = AnchorMode::DM_B;
    opts.nlf_mode = NlfMode::STATIC;
    if (run_workload_with_options(opts) != static_cast<int>(ExitCode::CLI_ARG_ERROR)) return EXIT_FAILURE;
    std::cout << "PASS engine ownership traits and direct runner configuration rejection\n";
    return EXIT_SUCCESS;
#endif
}
