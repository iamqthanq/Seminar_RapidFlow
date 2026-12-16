#include "rapidflow_apx/streaming_engine.h"

#include <iostream>
#include <limits>
#include <stdexcept>

namespace rapidflow_apx {
struct NativeDmBAccess {
    static FcmStatus initialize_fcm(ApxStreamingEngine& engine, uint64_t limit) {
        return engine.initialize_fcm(limit);
    }
    static void set_test_limit(ApxStreamingEngine& engine, uint64_t limit) {
        engine.fcm_.value().limit = limit;
    }
    static OrderCScratch::Status cap_order_c(ApxStreamingEngine& engine) {
        return engine.initialize_order_c(0, OrderCScratch::init_cap, OrderCWork::default_limit);
    }
};
}

using namespace rapidflow_apx;

namespace {

void require(bool condition, const char* message) {
    if (!condition) throw std::runtime_error(message);
}

void guard_saturation() {
    FcmWork work;
    work.limit = std::numeric_limits<uint64_t>::max();
    work.charged = work.limit - 1;
    work.charge();
    require(work.charged == work.limit, "exact UINT64_MAX");
    try {
        work.charge();
        throw std::runtime_error("guard unexpectedly allowed overflow");
    } catch (const WorkBudgetExceededException&) {
        require(work.exhausted && work.charged == work.limit, "overflow must not change charge");
    }

    FcmTotals totals;
    totals.charged = std::numeric_limits<uint64_t>::max() - 1;
    work.charged = 2;
    totals.accumulate(work);
    require(totals.charged.overflowed(), "aggregate overflow must be reported");
}

void integrity_and_retry() {
    ApxAuthoritativeGraph graph;
    graph.load_baseline({{0, 0}, {1, 1}, {2, 2}}, {{0, 2, 0}, {1, 2, 0}});
    ApxTypedCodec codec;
    const auto label = TypedLabel::from_int(0);
    for (uint32_t i = 0; i < 3; ++i) {
        codec.intern_data_vertex(i);
        codec.intern_query_vertex(i);
        codec.intern_vertex_label(TypedLabel::from_int(i));
    }
    codec.intern_edge_label(label);
    ApxTupleSink sink(codec, {0, 1, 2});

    ApxQueryPlan unbuilt;
    ApxStreamingEngine invalid(graph, codec, sink, unbuilt, EngineType::M2);
    require(NativeDmBAccess::initialize_fcm(invalid, 0) == FcmStatus::INTEGRITY,
            "unbuilt query should fail integrity");

    ApxQueryPlan query;
    query.build(3, {0, 1, 2}, {{0, 1, 0}, {0, 2, 0}, {1, 2, 0}}, {0, 1, 2}, 0);
    ApxStreamingEngine engine(graph, codec, sink, query, EngineType::M2);
    require(NativeDmBAccess::cap_order_c(engine) == OrderCScratch::Status::CAP &&
                !engine.order_c_totals(), "ORDER-C cap must leave fallback active");
    require(NativeDmBAccess::initialize_fcm(engine, 12) == FcmStatus::COMPLETE, "fused initialization");
    require(NativeDmBAccess::initialize_fcm(engine, 13) == FcmStatus::INTEGRITY,
            "reinitialization must fail integrity");
    const auto failed = engine.execute_step({UpdateOp::INSERT, 0, 1, label}, 0);
    require(!failed.committed && failed.status == StepStatus::CALLBACK_ABORTED &&
                !graph.has_edge(0, 1) && engine.fcm_totals().reserved == 0,
            "first update must roll back before reservation");

    NativeDmBAccess::set_test_limit(engine, 13);
    const auto retried = engine.execute_step({UpdateOp::INSERT, 0, 1, label}, 1);
    require(retried.committed && graph.has_edge(0, 1) && retried.entered_tuples.size() == 1,
            "retry must commit the same insertion and emit");
    const auto deleted = engine.execute_step({UpdateOp::DELETE, 1, 0, label}, 2);
    require(deleted.committed && !graph.has_edge(0, 1) && deleted.exited_tuples.size() == 1,
            "subsequent delete must get its own budget");
    const auto& totals = engine.fcm_totals();
    require(totals.charged == 30 && totals.reserved == 18 && totals.applied == 10 &&
                totals.undone == 8 && totals.exhausted_steps == 1,
            "retry totals must distinguish work and reservation");
}

} // namespace

int main() {
    try {
        guard_saturation();
        std::cout << "saturation PASS\n";
        integrity_and_retry();
        std::cout << "integrity and in-process retry PASS\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
