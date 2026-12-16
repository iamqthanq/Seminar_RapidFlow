#include "rapidflow_apx/engine_counters.h"
#include <cassert>
#include <iostream>

using namespace rapidflow_apx;

int main() {
    EngineCounters c;
    c.charge_work(500000);
    try { c.charge_work(); assert(false); }
    catch (const WorkBudgetExceededException&) {}
    assert(c.work_units == 500001);
    c.max_work = 0;
    c.reset_step();
    try { c.check_work_budget(); assert(false); }
    catch (const WorkBudgetExceededException&) {}
    c.max_work = std::nullopt;
    c.charge_work(500001);
    c.check_work_budget();
    c.charge_work(UINT64_MAX - 500001);
    assert(c.work_units == UINT64_MAX && !c.work_units.overflowed());
    try { c.charge_work(); assert(false); }
    catch (const WorkBudgetExceededException&) {}
    assert(c.work_units == UINT64_MAX && !c.work_units.overflowed());
    EngineCounters cumulative;
    cumulative.accumulate(c);
    c.reset_step();
    c.charge_work();
    cumulative.accumulate(c);
    assert(cumulative.work_units == UINT64_MAX && cumulative.work_units.overflowed());
    DiagnosticCounter observations(UINT64_MAX);
    ++observations;
    assert(observations == UINT64_MAX && observations.overflowed());
    auto delta = observations.delta_from(DiagnosticCounter(UINT64_MAX));
    assert(delta.overflowed());
    std::cout << "PASS: zero, finite boundary, unlimited accounting, exact UINT64_MAX, checked charge overflow, cumulative and diagnostic overflow\n";
}
