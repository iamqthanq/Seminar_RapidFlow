#include "harness_runner.h"
#include "rapidflow_apx/frontier_order.h"
#include "rapidflow_apx/query_plan.h"

#include <algorithm>
#include <iostream>
#include <numeric>
#include <stdexcept>
#include <tuple>

using namespace rapidflow_apx;

namespace {
enum class Fault { OFF, ALLOCATION, DUPLICATE, OUT_OF_RANGE, ANCHOR };
Fault fault = Fault::OFF;
int hits = 0;
void check(bool ok, const char* name) {
    if (!ok) throw std::runtime_error(name);
}

std::vector<uint32_t> expected(const ApxQueryPlan& q, uint32_t anchor) {
    const auto n = q.get_vertices_count(), m = q.get_edges_count();
    const auto a = q.get_edge(anchor);
    std::vector<uint32_t> placed{a.u, a.v};
    while (placed.size() < n) {
        uint32_t choice = n;
        std::pair<int, int> best{-1,-1};
        for (auto u : q.get_canonical_order()) {
            if (std::find(placed.begin(), placed.end(), u) != placed.end()) continue;
            // Deliberately recompute from the original edge relation, not builder incidence.
            std::pair<int, int> score{};
            for (uint32_t j = 0; j < m; ++j) {
                const auto e = q.get_edge(j);
                if (e.u != u && e.v != u) continue;
                const auto other = e.u == u ? e.v : e.u;
                ++score.second;
                score.first += std::find(placed.begin(), placed.end(), other) != placed.end();
            }
            if (score > best) {
                choice = u;
                best = score;
            }
        }
        check(choice < n, "oracle placement");
        placed.push_back(choice);
    }
    auto key = [&](uint32_t j) {
        const auto e = q.get_edge(j);
        const auto a = std::find(placed.begin(), placed.end(), e.u);
        const auto b = std::find(placed.begin(), placed.end(), e.v);
        return std::make_tuple(std::max(a,b),std::min(a,b),j);
    };
    std::vector<uint32_t> rows(m);
    std::iota(rows.begin(),rows.end(),0);
    std::sort(rows.begin(),rows.end(),[&](auto a,auto b) { return key(a) < key(b); });
    return rows;
}

void query_test(uint32_t n, std::vector<QueryEdge> edges, bool reorder) {
    std::vector<uint32_t> canonical(n);
    std::iota(canonical.begin(),canonical.end(),0);
    if (reorder) {
        std::reverse(edges.begin(),edges.end());
        std::reverse(canonical.begin(),canonical.end());
    }
    std::vector<uint32_t> labels(n, 0);
    if (reorder) labels.front() = 1;
    ApxQueryPlan q;
    q.build(n,labels,edges,canonical,0);
    std::unique_ptr<const FrontierOrder> ranks;
    const auto normal = FrontierOrder::build(q, nullptr, ranks);
    const auto m = q.get_edges_count();
    check(normal.status == FrontierStatus::COMPLETE && normal.rows == m && normal.entries == m*m, "legacy coverage");
    for (uint32_t j=0;j<m;++j) {
        const auto oracle = expected(q,j);
        const auto* row = ranks->row(q,j);
        check(std::equal(oracle.begin(),oracle.end(),row),"exact rank");
    }
    if (n==4 && m==6) {
        const std::vector<uint32_t> tie{0,1,3,2,4,5};
        check(std::equal(tie.begin(), tie.end(), ranks->row(q,0)), "K4 tie");
    }
    auto orbit = build_query_orbit_plan(q,true);
    const auto* plan = orbit.usable_plan();
    check(plan != nullptr, "orbit preparation");
    std::unique_ptr<const FrontierOrder> reps;
    const auto paired = FrontierOrder::build(q,plan,reps);
    std::vector<bool> needed(m, false);
    for (size_t i=0;i<plan->anchor_count();++i) {
        if (plan->representatives()[i]==i) needed[plan->anchors()[i].edge_index] = true;
    }
    check(paired.status==FrontierStatus::COMPLETE && paired.rows==std::count(needed.begin(),needed.end(),true),
          "representative coverage");
    for (uint32_t j=0;j<m;++j) {
        if (needed[j]) {
            const auto oracle = expected(q,j);
            check(std::equal(oracle.begin(),oracle.end(),reps->row(q,j)),"representative rank");
        } else {
            bool rejected = false;
            try { reps->row(q,j); } catch (const InvariantViolationException&) { rejected = true; }
            check(rejected, "missing row");
        }
    }
    FrontierLimits limit;
    limit.vertices=n; limit.edges=m; limit.bytes=normal.peak_bytes; limit.work=normal.work;
    std::unique_ptr<const FrontierOrder> exact;
    check(FrontierOrder::build(q,nullptr,exact,limit).status == FrontierStatus::COMPLETE,"exact cap");
    for (int i=0;i<4;++i) {
        auto lower = limit;
        switch (i) {
        case 0: --lower.vertices; break;
        case 1: --lower.edges; break;
        case 2: --lower.bytes; break;
        default: --lower.work; break;
        }
        std::unique_ptr<const FrontierOrder> attempt;
        check(FrontierOrder::build(q,nullptr,attempt,lower).status==FrontierStatus::CAP && !attempt,
              "one below cap admits no partial state");
    }
    const auto zero_caps = {FrontierLimits{0,m,normal.peak_bytes,normal.work},
                            FrontierLimits{n,0,normal.peak_bytes,normal.work},
                            FrontierLimits{n,m,0,normal.work},
                            FrontierLimits{n,m,normal.peak_bytes,0}};
    for (const auto cap : zero_caps) {
        std::unique_ptr<const FrontierOrder> attempt;
        check(FrontierOrder::build(q,nullptr,attempt,cap).status==FrontierStatus::CAP && !attempt,
              "zero cap admits no partial state");
    }
    if (m>1) {
        for (const auto kind : {Fault::ALLOCATION,Fault::DUPLICATE,Fault::OUT_OF_RANGE,Fault::ANCHOR}) {
            fault=kind;
            hits=0;
            std::unique_ptr<const FrontierOrder> attempt;
            const auto report=FrontierOrder::build(q,nullptr,attempt);
            const auto status=kind==Fault::ALLOCATION ? FrontierStatus::OPTIONAL_ALLOC : FrontierStatus::INTEGRITY;
            check(hits==1 && !attempt && report.status==status,"targeted builder failure");
        }
        fault=Fault::OFF;
    }
    std::cout << "PASS " << n << '/' << m << " reordered=" << reorder << "\n";
}
}

namespace rapidflow_apx::frontier_test {
void before_allocation() {
    if (fault == Fault::ALLOCATION) {
        ++hits;
        throw std::bad_alloc{};
    }
}
void before_certificate(uint32_t* row,uint32_t m) {
    if (fault==Fault::DUPLICATE) row[1]=row[0];
    else if (fault==Fault::OUT_OF_RANGE) row[1]=m;
    else if (fault==Fault::ANCHOR) std::swap(row[0],row[1]);
    else return;
    ++hits;
}
}

int main(int argc, char** argv) {
    if (argc == 5) {
        const std::string kind = argv[1];
        if (kind == "allocation" || kind == "disabled-allocation") fault = Fault::ALLOCATION;
        else if (kind == "certificate") fault = Fault::DUPLICATE;
        else if (kind != "off") return 1;
        HarnessOptions opts;
        opts.input_mode = InputMode::LEGACY_JSON;
        opts.workload_path = argv[2];
        opts.output_path = argv[3];
        opts.anchor_mode = std::string(argv[4]) == "dm-b" ? AnchorMode::DM_B : AnchorMode::LEGACY;
        opts.static_frontier = kind != "disabled-allocation";
        opts.resource_policy = ResourcePolicy::FULL;
        const int result = run_workload_with_options(opts);
        if (kind == "disabled-allocation" && hits != 0) return 1;
        std::cerr << "frontier test fault hits = " << hits << '\n';
        return result;
    }
    if (argc != 1) return 1;

    try {
        query_test(2,{{0,1,0}},false);
        query_test(3,{{0,1,0},{0,2,0},{1,2,0}},false);
        query_test(4,{{0,1,0},{1,2,0},{2,3,0},{0,3,0}},true);
        query_test(4,{{0,1,0},{0,2,0},{1,2,0},{0,3,0},{2,3,0}},false);
        const std::vector<QueryEdge> k4{{0,1,0},{0,2,0},{0,3,0},{1,2,0},{1,3,0},{2,3,0}};
        query_test(4,k4,false);
        query_test(4,k4,true);
        std::vector<QueryEdge> k33;
        for (uint32_t a=0;a<3;++a) for (uint32_t b=3;b<6;++b) k33.push_back({a,b,0});
        query_test(6,k33,false);
        query_test(5,{{0,1,0},{1,2,0},{0,2,0},{2,3,0},{3,4,1}},true);
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
