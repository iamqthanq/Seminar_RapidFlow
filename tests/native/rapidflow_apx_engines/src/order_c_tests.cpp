#include "harness_runner.h"
#include "rapidflow_apx/m2_event_engine.h"

#include <iostream>
#include <map>
#include <random>

using namespace rapidflow_apx;

namespace {

using Relation = std::map<std::pair<uint32_t,uint32_t>, uint32_t>;
using Vertices = std::vector<std::pair<uint32_t,uint32_t>>;
using Edges = std::vector<std::tuple<uint32_t,uint32_t,uint32_t>>;
constexpr auto unassigned = ApxM2EventEngine::UNASSIGNED;

void require(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}

Vertices vertices(uint32_t n) {
    Vertices result;
    for (uint32_t i = 0; i < n; ++i) result.emplace_back(i,0);
    return result;
}

Edges edges(const Relation& rel) {
    Edges result;
    for (const auto& [pair,label] : rel) result.emplace_back(pair.first,pair.second,label);
    return result;
}

struct Oracle {
    uint64_t phases = 0;
    uint64_t observations = 0;

    void check(const ApxAuthoritativeGraph& graph, const Relation& ref, const char* phase) {
        const auto n = graph.get_vertices_count();
        uint64_t sum = 0;
        require(graph.get_edges_count() == ref.size(), "edge count");
        std::cout << "phase " << ++phases << ' ' << phase << " n=" << n << " m=" << ref.size() << '\n';
        for (uint32_t u = 0; u < n; ++u) {
            std::vector<uint32_t> expected;
            for (uint32_t v = 0; v < n; ++v) {
                const auto it = ref.find(std::minmax(u,v));
                const auto label = graph.get_edge_label(u,v);
                require(label.exists == (it != ref.end()) && graph.has_edge(u,v) == label.exists, "edge membership");
                if (it != ref.end()) {
                    require(label.label == it->second, "effective label");
                    expected.push_back(v);
                    std::cout << "edge " << u << ' ' << v << ' ' << label.label << '\n';
                }
            }
            const auto a0 = graph.get_degree(u);
            const auto a1 = graph.get_effective_degree_count_only(u);
            require(graph.get_neighbors(u) == expected, "neighbor row");
            require(a0 == expected.size() && a1 == a0, "independent effective degree mismatch");
            sum += a1;
            ++observations;
            std::cout << "degree " << u << ' ' << expected.size() << ' ' << a0 << ' ' << a1 << '\n';
        }
        require(sum == 2*ref.size(), "handshake sum");
    }
};

void lifecycle() {
    Oracle oracle;
    ApxAuthoritativeGraph graph;
    graph.load_baseline({},{});
    oracle.check(graph,{},"empty graph");
    const Vertices dense = vertices(7);
    Relation committed{{{0,1},0}};
    graph.load_baseline(dense,edges(committed));
    oracle.check(graph,committed,"base and isolated");

    ApxTypedCodec codec;
    for (auto i : dense) codec.intern_data_vertex(i.first == 0 ? -19 : int64_t{i.first} * 17);
    const auto original = TypedLabel::from_int(1);
    const auto typed = TypedLabel::from_string("1");
    const auto original_id = codec.intern_edge_label(original);
    const auto typed_id = codec.intern_edge_label(typed);
    require(original_id==0 && typed_id!=original_id, "typed labels");
    ApxTupleSink sink(codec,{0,1});
    ApxTransactionManager tx(graph,codec,sink);
    auto before = committed;
    auto after = committed;
    after.clear();
    auto run = [&](UpdateOp op, const TypedLabel& label, bool commit) {
        bool reached = false;
        const auto& ref = op == UpdateOp::INSERT ? after : before;
        auto result = tx.execute_update(UpdateOperation{op,17,-19,label},
            [&](const ApxAuthoritativeGraph& snapshot,const UpdateOperation&,uint32_t,uint32_t,uint32_t) {
                reached = true;
                oracle.check(snapshot,ref,op==UpdateOp::INSERT ? "INSERT-after" : "DELETE-before");
                return commit;
            });
        require(reached && result.committed == commit, "callback reached and commit disposition");
        oracle.check(graph,commit?after:before,commit?"post-commit (delivery independent)":"rollback");
    };
    run(UpdateOp::DELETE,original,true);
    const auto cp = graph.create_checkpoint();
    require(cp.overlay_labels.empty() && cp.tombstones.size()==1, "tombstone-only witness");
    before = after;
    after[{0,1}] = typed_id;
    run(UpdateOp::INSERT,typed,false);
    run(UpdateOp::INSERT,typed,true);
    graph.begin_transaction();
    require(!graph.apply_insert(0,1,typed_id),"duplicate INSERT");
    require(!graph.apply_delete(0,1,original_id),"wrong label DELETE");
    require(!graph.apply_insert(0,0,typed_id) && !graph.apply_insert(0,99,typed_id),"invalid endpoints");
    require(!graph.apply_delete(2,3,typed_id),"missing DELETE");
    require(!graph.apply_insert(2,3,typed_id,true),"partial forward failure");
    oracle.check(graph,after,"rejected mutations");
    graph.rollback_transaction();
    graph.begin_transaction();
    require(graph.apply_delete(1,0,typed_id),"tentative DELETE");
    oracle.check(graph,{},"pending reinserted edge DELETE");
    graph.rollback_transaction();
    oracle.check(graph,after,"after DELETE rollback");
    graph.begin_transaction();
    require(graph.apply_delete(0,1,typed_id),"DELETE retry");
    graph.commit_transaction();
    oracle.check(graph,{},"physical cleanup");
    graph.restore_checkpoint(cp);
    oracle.check(graph,{},"restored checkpoint");

    std::mt19937 rng(58059);
    uint32_t attempts = 0, commits = 0, aborts = 0, rejections = 0;
    for (uint32_t seq=0; seq<64; ++seq) {
        auto initial = Relation{{{0,1},0},{{1,2},1},{{1,3},2}};
        graph.load_baseline(dense,edges(initial));
        auto ref = initial;
        for (uint32_t iter=0; iter<40; ++iter) {
            ++attempts;
            const auto u = rng()%7, v = rng()%7, label = rng()%3;
            const std::pair<uint32_t,uint32_t> key = std::minmax(u,v);
            const bool insert = rng()%2;
            const auto old = ref.find(key);
            const bool valid = u != v && (insert ? old==ref.end() : old!=ref.end() && old->second==label);
            const bool partial = insert && iter%11==0;
            graph.begin_transaction();
            const bool changed = insert ? graph.apply_insert(u,v,label,partial) : graph.apply_delete(u,v,label);
            require(changed == (valid && !partial), "random admission");
            auto tentative = ref;
            if (changed) {
                if (insert) tentative[key] = label;
                else tentative.erase(key);
            } else {
                ++rejections;
            }
            oracle.check(graph,tentative,"random tentative or rejected");
            if (iter%3==0) {
                graph.rollback_transaction();
                aborts += changed;
            } else {
                graph.commit_transaction();
                ref = tentative;
                commits += changed;
            }
            oracle.check(graph,ref,"random quiescent");
        }
    }
    std::cout << "PASS lifecycle phases=" << oracle.phases << " vertex_checks=" << oracle.observations
              << " attempts=" << attempts << " commits=" << commits << " aborts=" << aborts
              << " rejections=" << rejections << '\n';
}

void hub() {
    constexpr uint32_t n = 70001;
    Edges base;
    for (uint32_t i=1;i<n;++i) base.emplace_back(0,i,0);
    ApxAuthoritativeGraph graph;
    graph.load_baseline(vertices(n),base);
    auto verify = [&](uint32_t expected, uint64_t overlay) {
        OrderCWork work;
        require(graph.get_effective_degree_count_only(0,&work) == expected &&
                graph.get_degree(0) == expected,"hub effective degree");
        require(work.base_entries == n-1 && work.overlay_entries == overlay &&
                work.used == n-1+overlay,"hub physical accounting");
        std::cout << "hub degree=" << expected << " base=" << uint64_t(work.base_entries)
                  << " overlay=" << uint64_t(work.overlay_entries) << '\n';
    };
    verify(n-1,0);
    require(graph.apply_delete(0,1,0),"hub tombstone");
    verify(n-2,0);
    graph.begin_transaction();
    require(graph.apply_insert(1,0,1),"hub reinsertion");
    verify(n-1,1);
    graph.commit_transaction();

    for (uint64_t limit : {uint64_t{0},uint64_t{1},uint64_t{69999},uint64_t{70000},uint64_t{70001},uint64_t{70002}}) {
        OrderCWork work;
        work.limit = limit;
        bool failed = false;
        try { require(graph.get_effective_degree_count_only(0,&work)==n-1,"hub exact cap degree"); }
        catch (const WorkBudgetExceededException&) { failed = true; }
        require(failed==(limit<70001) && work.exhausted==failed &&
                work.used==std::min(limit,uint64_t{70001}),"hub pre-entry admission");
        std::cout << "hub limit=" << limit << " charged=" << work.used << " exhausted=" << failed << '\n';
    }
    OrderCWork arithmetic;
    arithmetic.limit = std::numeric_limits<uint64_t>::max();
    arithmetic.used = arithmetic.limit - 1;
    arithmetic.charge();
    bool rejected = false;
    try { arithmetic.charge(); } catch (const WorkBudgetExceededException&) { rejected = true; }
    require(rejected && arithmetic.used == arithmetic.limit,"counter overflow");
    rejected = false;
    try { graph.get_effective_degree_count_only(n); } catch (const InvariantViolationException&) { rejected = true; }
    require(rejected,"invalid dense vertex");
    std::cout << "PASS hub and numeric bounds\n";
}

void selector() {
    const Relation rel{{{0,1},0},{{0,2},0},{{0,3},0},{{1,2},0},{{3,4},0}};
    ApxAuthoritativeGraph graph;
    graph.load_baseline(vertices(6),edges(rel));
    const std::vector<QueryEdge> qedges{{3,0,0},{0,2,0},{2,1,0},{1,0,0},{3,2,0},{1,3,0}};
    ApxQueryPlan query;
    query.build(4,{0,0,0,0},qedges,{0,1,2,3},1);
    auto reverse = qedges;
    std::reverse(reverse.begin(),reverse.end());
    ApxQueryPlan reordered;
    reordered.build(4,{0,0,0,0},reverse,{0,1,2,3},1);
    std::unique_ptr<OrderCScratch> scratch;
    using Status = OrderCScratch::Status;
    const auto bytes = OrderCScratch::accounted_bytes(4);
    require(OrderCScratch::prepare(4,scratch,bytes-1,4)==Status::CAP && !scratch,"bytes one below");
    require(OrderCScratch::prepare(4,scratch,bytes,3)==Status::CAP && !scratch,"init one below");
    require(OrderCScratch::prepare(4,scratch,0,0)==Status::CAP && !scratch,"caps zero");
    require(OrderCScratch::prepare(4,scratch,bytes+1,5)==Status::COMPLETE,"one above exact");
    scratch.reset();
    require(OrderCScratch::prepare(4,scratch,bytes,4)==Status::COMPLETE,"exact cap");
    require(OrderCScratch::prepare(4,scratch)==Status::INTEGRITY,"double publication");
    std::unique_ptr<OrderCScratch> absent;
    require(OrderCScratch::prepare(1,absent)==Status::INTEGRITY && !absent,"invalid dimensions");

    uint32_t comparisons=0, singletons=0, reused=0, empty=0;
    for (const auto* plan : {&query,&reordered}) {
        for (const auto mapping : {std::vector<uint32_t>{0,1,unassigned,unassigned},
                                  std::vector<uint32_t>{2,3,unassigned,unassigned},
                                  std::vector<uint32_t>{1,4,unassigned,unassigned}}) {
            for (unsigned mask=0;mask<64;++mask) {
                std::vector<EdgeCommitment> status(6,EdgeCommitment::UNKNOWN);
                for (unsigned i=0;i<6;++i)
                    if (mask & (1u<<i)) status[i]=i%2 ? EdgeCommitment::MISSING : EdgeCommitment::PRESENT;
                std::vector<std::pair<uint32_t,uint32_t>> scores;
                for (unsigned i=0;i<6;++i) {
                    const auto edge=plan->get_edge(i);
                    require(edge.u==query.get_edge(i).u && edge.v==query.get_edge(i).v,"sealed ordering");
                    if (status[i]!=EdgeCommitment::UNKNOWN) continue;
                    const auto hit0=mapping[edge.u], hit1=mapping[edge.v];
                    if ((hit0==unassigned)==(hit1==unassigned)) continue;
                    const auto data=hit0==unassigned?hit1:hit0;
                    uint32_t degree=0;
                    for (const auto& [key,label] : rel) degree += key.first==data || key.second==data;
                    scores.emplace_back(degree,i);
                }
                scratch->work = {};
                if (scores.empty()) {
                    bool caught=false;
                    try { scratch->select(*plan,graph,mapping,status); }
                    catch (const InvariantViolationException&) { caught=true; }
                    require(caught,"empty frontier invariant");
                    ++empty;
                    continue;
                }
                std::sort(scores.begin(),scores.end());
                const auto actual=scratch->select(*plan,graph,mapping,status);
                require(actual==static_cast<int>(scores[0].second),"independent native selector mismatch");
                require(scratch->work.probes==6 && scratch->work.eligible==scores.size(),"eligibility counts");
                const auto& work=scratch->work;
                require(work.used==work.probes+work.reads+work.base_entries+work.overlay_entries+
                        work.comparisons+work.cleared,"selector units");
                if (scores.size()==1) {
                    require(work.reads==0 && work.cleared==0 && work.singletons==1,"singleton degree bypass");
                    ++singletons;
                } else {
                    require(work.cleared==4 && work.reads+work.reuses==scores.size() &&
                            work.comparisons==scores.size()-1,"query-lifetime reuse counters");
                    reused += work.reuses != 0;
                }
                ++comparisons;
                std::cout << "decision " << actual << " expected=" << scores[0].second << " mask=" << mask
                          << " mapped=" << mapping[0] << ',' << mapping[1] << " score=" << scores[0].first
                          << " reads=" << uint64_t(work.reads) << " reuse=" << uint64_t(work.reuses) << " eligible";
                for (const auto [degree,i]:scores) std::cout << ' ' << i << ':' << degree;
                std::cout << '\n';
            }
        }
    }
    require(comparisons && singletons && reused && empty,"selector coverage");
    std::cout << "PASS selector comparisons=" << comparisons << " singletons=" << singletons
              << " reused=" << reused << " empty=" << empty << '\n';
}

} // namespace

int main(int argc,char** argv) {
    try {
        if (argc == 2 && std::string(argv[1]) == "hub") {
            hub();
            return 0;
        }
        if (argc == 2 && std::string(argv[1]) == "selector") {
            selector();
            return 0;
        }
        if (argc == 2 && std::string(argv[1]) == "lifecycle") {
            lifecycle();
            return 0;
        }
        if (argc == 8 && std::string(argv[1]) == "run") {
            HarnessOptions opts;
            opts.order_c = true;
            opts.if3_digest = true;
            opts.profile_flag_seen = opts.profiling_enabled = std::string(argv[7]) == "profile";
            opts.resource_policy = ResourcePolicy::FULL;
            opts.anchor_mode = std::string(argv[6])=="dm-b"?AnchorMode::DM_B:AnchorMode::LEGACY;
            opts.input_mode = InputMode::LEGACY_JSON;
            opts.workload_path = argv[2];
            opts.output_path = argv[3];
            opts.order_c_step_limit = std::stoull(argv[4]);
            opts.order_c_bytes = std::stoull(argv[5]);
            return run_workload_with_options(opts);
        }
        return 1;
    } catch (const std::exception& ex) {
        std::cerr << "FAIL " << ex.what() << '\n';
        return 1;
    }
}
