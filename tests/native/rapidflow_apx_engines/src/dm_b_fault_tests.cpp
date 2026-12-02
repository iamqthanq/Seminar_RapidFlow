#include "harness_runner.h"

#include <cstdlib>
#include <iostream>
#include <limits>
#include <new>
#include <string_view>
#include <stdexcept>

namespace {

enum class Fault {
    NONE, BEFORE, MID, LAST, OVERFLOW, FORMULA, GATHER, SINK, DUPLICATE,
    NONINJECTIVE, INVARIANT, MEMBER, RANGE, CAP, META_ALLOC, SCRATCH, BAD_CERT, EMPTY_COMPLETE
};
thread_local Fault fault = Fault::NONE;
thread_local size_t staged = 0;
thread_local size_t sink_allocation_countdown = 0;
thread_local size_t sink_allocation_ordinal = 1;
thread_local size_t sink_member = 0;
thread_local size_t sink_calls_armed = 0;

struct ScopedSinkAllocationFault {
    explicit ScopedSinkAllocationFault(size_t ordinal) {
        ++sink_calls_armed;
        sink_allocation_countdown = ordinal;
    }
    ~ScopedSinkAllocationFault() { sink_allocation_countdown = 0; }
};
thread_local size_t sink_allocation_failures = 0;
thread_local size_t builds = 0;
thread_local rapidflow_apx::OrbitStage allocation_stage = rapidflow_apx::OrbitStage::ENUMERATION;
using rapidflow_apx::OrbitLimits;
thread_local size_t OrbitLimits::* cap_limit = &OrbitLimits::assignments;
thread_local size_t selected_step = 0;
thread_local size_t current_step = 0;
thread_local bool select_by_step = false;

Fault online_fault() {
    return !select_by_step || selected_step == current_step ? fault : Fault::NONE;
}

} // namespace

void* operator new(std::size_t size) {
    if (sink_allocation_countdown && --sink_allocation_countdown == 0) {
        ++sink_allocation_failures;
        throw std::bad_alloc();
    }
    if (void* ptr = std::malloc(size == 0 ? 1 : size)) return ptr;
    throw std::bad_alloc();
}
void operator delete(void* ptr) noexcept { std::free(ptr); }
void operator delete(void* ptr, std::size_t) noexcept { std::free(ptr); }

namespace rapidflow_apx::dm_b_test {

QueryOrbitResult prepare(const ApxQueryPlan& query) {
    ++builds;
    if (fault == Fault::CAP) {
        OrbitLimits limits;
        limits.*cap_limit = 0;
        return build_query_orbit_plan(query, true, limits);
    }
    if (fault == Fault::META_ALLOC) orbit_test::fail_next_allocation_at(allocation_stage);
    if (fault == Fault::BAD_CERT || fault == Fault::EMPTY_COMPLETE) {
        auto result = build_query_orbit_plan(query, true);
        result.plan.reset();
        if (fault == Fault::BAD_CERT) result.report.status = OrbitStatus::INTEGRITY_FAILURE;
        return result;
    }
    return build_query_orbit_plan(query, true);
}

void before_scratch() {
    if (fault == Fault::SCRATCH) throw std::bad_alloc();
}

void before_member(EngineCounters& counters, size_t& n) {
    if (online_fault() == Fault::BEFORE) throw FaultInjectedException("before first member");
    if (online_fault() == Fault::FORMULA) n = std::numeric_limits<size_t>::max();
    if (online_fault() == Fault::OVERFLOW) counters.work_units = UINT64_MAX - 1;
}

void member_id(uint32_t& id) {
    if (online_fault() == Fault::MEMBER) id = UINT32_MAX;
}
void range(size_t& first, size_t& last) {
    if (online_fault() == Fault::RANGE) first = last;
}

void gather(const uint16_t*& inverse, size_t n) {
    if (online_fault() == Fault::GATHER) throw std::bad_alloc();
    if (online_fault() == Fault::INVARIANT) {
        static thread_local uint16_t invalid[OrbitLimits::max_query_vertices];
        invalid[0] = static_cast<uint16_t>(n);
        inverse = invalid;
    }
}

void emit(ApxTupleSink& sink, std::vector<uint32_t>& scratch) {
    if (online_fault() == Fault::NONINJECTIVE) scratch[1] = scratch[0];
    if (online_fault() == Fault::SINK && staged == sink_member) {
        const ScopedSinkAllocationFault allocation_fault(sink_allocation_ordinal);
        sink.emit_mapping(scratch);
        return;
    }
    sink.emit_mapping(scratch);
    if (online_fault() == Fault::DUPLICATE) sink.emit_mapping(scratch);
}

void after_emit() {
    ++staged;
    if ((online_fault() == Fault::MID && staged == 1) || (online_fault() == Fault::LAST && staged == 2)) {
        throw FaultInjectedException("after staging member");
    }
}

} // namespace rapidflow_apx::dm_b_test

namespace rapidflow_apx {
struct DmBTestAccess {
    static auto initialize(ApxStreamingEngine& engine) { return engine.initialize_dm_b(); }
};
}

using namespace rapidflow_apx;

namespace {

void require(bool value, const char* detail) {
    if (!value) throw std::runtime_error(detail);
}

void zero_budget(UpdateOp op) {
    ApxTypedCodec codec;
    const auto label = TypedLabel::from_int(0);
    const auto unrelated = TypedLabel::from_int(1);
    const auto vertex_label = codec.intern_vertex_label(label);
    const auto edge_label = codec.intern_edge_label(label);
    for (uint32_t i = 0; i < 4; ++i) codec.intern_data_vertex(i);
    ApxQueryPlan builder;
    builder.build(2, {vertex_label, vertex_label}, {{0, 1, edge_label}}, {0, 1}, 0);
    const ApxQueryPlan query(std::move(builder));
    ApxAuthoritativeGraph graph;
    std::vector<std::tuple<uint32_t, uint32_t, uint32_t>> edges;
    const bool deleting = op == UpdateOp::DELETE;
    if (deleting) edges.emplace_back(0, 1, edge_label);
    graph.load_baseline({{0, vertex_label}, {1, vertex_label}, {2, vertex_label}, {3, vertex_label}}, edges);
    ApxTupleSink sink(codec, query.get_canonical_order());
    ApxStreamingEngine engine(graph, codec, sink, query, EngineType::M2, 0);
    require(!DmBTestAccess::initialize(engine).integrity_failure && engine.dm_b_active(), "DM-B complete");
    bool repeated_rejected = false;
    try {
        DmBTestAccess::initialize(engine);
    } catch (const InvariantViolationException&) {
        repeated_rejected = true;
    }
    require(repeated_rejected, "Repeated initialization");
    const auto step = engine.execute_step({op, 0, 1, label}, 0);
    require(step.status == StepStatus::CALLBACK_ABORTED && !step.committed, "zero-budget lifecycle");
    require(step.dm_b && step.dm_b->compatible == 0 && step.dm_b->visits == 0 &&
            step.step_counters.anchors_started == 0 && sink.raw_emissions() == 0, "zero-budget dispatch");
    require(graph.has_edge(0, 1) == deleting && codec.edge_labels_count() == 1, "rollback state");
    const auto bypass = engine.execute_step({UpdateOp::INSERT, 2, 3, unrelated}, 1);
    require(bypass.committed && bypass.step_counters.work_units == 0 && graph.has_edge(2, 3),
            "irrelevant update bypass");
    std::cout << "PASS " << (deleting ? "WORK_ZERO_DEL" : "WORK_ZERO_INS") << '\n';
}

} // namespace

int run_dm_b_fault_tests(int argc, char** argv) {
    try {
        if (argc > 1) {
            if (argc < 5) throw std::runtime_error("Expected FAULT STEP INPUT OUTPUT [format [purpose]]");
            const std::pair<std::string_view, Fault> modes[] = {
                {"before", Fault::BEFORE}, {"mid", Fault::MID}, {"last", Fault::LAST},
                {"overflow", Fault::OVERFLOW}, {"formula", Fault::FORMULA}, {"gather", Fault::GATHER},
                {"sink", Fault::SINK}, {"duplicate", Fault::DUPLICATE}, {"noninjective", Fault::NONINJECTIVE},
                {"invariant", Fault::INVARIANT}, {"member", Fault::MEMBER}, {"range", Fault::RANGE},
                {"meta-alloc", Fault::META_ALLOC},
                {"meta-alloc-query", Fault::META_ALLOC}, {"meta-alloc-partition", Fault::META_ALLOC},
                {"meta-alloc-witnesses", Fault::META_ALLOC}, {"meta-alloc-certificate", Fault::META_ALLOC},
                {"scratch", Fault::SCRATCH}, {"bad-cert", Fault::BAD_CERT}, {"empty-complete", Fault::EMPTY_COMPLETE},
                {"off", Fault::NONE}, {"normal", Fault::NONE},
            };
            const std::string_view name = argv[1];
            bool found = false;
            for (const auto& [key, value] : modes) {
                if (name == key) { fault = value; found = true; break; }
            }
            const std::pair<std::string_view, size_t OrbitLimits::*> caps[] = {
                {"cap", &OrbitLimits::assignments}, {"cap-automorphisms", &OrbitLimits::automorphisms},
                {"cap-pair-checks", &OrbitLimits::pair_checks}, {"cap-anchor-images", &OrbitLimits::anchor_images},
                {"cap-work", &OrbitLimits::work}, {"cap-bytes", &OrbitLimits::bytes}
            };
            for (const auto& [key, limit] : caps) {
                if (name == key) { fault = Fault::CAP; cap_limit = limit; found = true; break; }
            }
            require(found, "unknown fault");
            if (name == "meta-alloc-query") allocation_stage = OrbitStage::QUERY;
            if (name == "meta-alloc-partition") allocation_stage = OrbitStage::PARTITION;
            if (name == "meta-alloc-witnesses") allocation_stage = OrbitStage::WITNESSES;
            if (name == "meta-alloc-certificate") allocation_stage = OrbitStage::CERTIFICATE;
            select_by_step = true;
            selected_step = std::stoull(argv[2]);
            require(argc <= 7 || (argc == 9 && fault == Fault::SINK),
                    "Expected optional MEMBER ALLOCATION only for the sink fault");
            if (argc == 9) {
                sink_member = std::stoull(argv[7]);
                sink_allocation_ordinal = std::stoull(argv[8]);
                require(sink_allocation_ordinal > 0, "Allocation ordinals start at 1");
            }
            HarnessOptions opts;
            opts.if3_digest = std::getenv("RF54_TEST_IF3_DIGEST") != nullptr;
            opts.fused_validation = std::getenv("RF60_TEST_FUSED_VALIDATION") != nullptr;
            opts.static_frontier = std::getenv("RF56_TEST_STATIC_FRONTIER") != nullptr;
            opts.order_c = std::getenv("RF58_TEST_ORDER_C") != nullptr;
#if defined(__SANITIZE_ADDRESS__)
            opts.apply_process_limits = false; // External watchdog, ASan needs its shadow address space.
#endif
            opts.anchor_mode = name == "off" ? AnchorMode::LEGACY : AnchorMode::DM_B;
            opts.engine_str = "m2";
            opts.output_path = argv[4];
            opts.wall_timeout_seconds = 10;
            const std::string_view format = argc > 5 ? argv[5] : "json";
            if (format == "managed") {
                opts.manifest_path = argv[3];
            } else if (format == "raw") {
                const std::string dir = argv[3];
                opts.data_graph_path = dir + "/data.graph";
                opts.query_graph_path = dir + "/query.graph";
                opts.stream_path = dir + "/stream.update";
                opts.cli_k = 0;
                opts.cli_k_set = true;
            } else {
                opts.workload_path = argv[3];
            }
            if (argc > 6) {
                require(parse_execution_purpose(argv[6], opts.execution_purpose), "unknown purpose");
                opts.explicit_execution_purpose = true;
            }
            const int rc = run_workload_with_options(opts, [](MeasurementStage stage, uint64_t step, void*) {
                if (stage == MeasurementStage::STEP_EXECUTE_START) {
                    current_step = step;
                    staged = 0;
                }
            });
            std::cout << "metadata_builds=" << builds
                      << " actual_sink_allocation_failures=" << sink_allocation_failures << '\n';
            if (name == "off") require(builds == 0, "legacy called optional builder");
            if (fault == Fault::SINK) {
                const bool reached = sink_allocation_failures == 1;
                // An earlier recoverable step can take precedence in the native exit code.
                const bool reached_path = rc == static_cast<int>(ExitCode::RESOURCE_LIMIT_ERROR) ||
                                          rc == static_cast<int>(ExitCode::STEP_FAILURE);
                const bool expected = sink_calls_armed == 1 && (reached ? reached_path : rc == 0);
                std::cout << "sink_probe=" << (!expected ? "UNEXPECTED_FAILURE" :
                    reached ? "FAULT_REACHED" : "FAULT_NOT_REACHED")
                    << " target_member=" << sink_member << " allocation_ordinal=" << sink_allocation_ordinal
                    << " armed_calls=" << sink_calls_armed << '\n';
                if (!expected) return EXIT_FAILURE;
            }
            return rc;
        }
        zero_budget(UpdateOp::INSERT);
        zero_budget(UpdateOp::DELETE);
        return EXIT_SUCCESS;
    } catch (const std::exception& error) {
        std::cerr << "FAIL " << error.what() << '\n';
        return EXIT_FAILURE;
    }
}
