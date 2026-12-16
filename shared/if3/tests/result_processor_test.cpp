#include "if3/result_processor.h"

#include <algorithm>
#include <exception>
#include <iostream>
#include <limits>
#include <random>
#include <stdexcept>
#include <string_view>

using namespace if3;

namespace {

void require(bool result) {
    if (!result) throw std::runtime_error("IF-3 assertion failed");
}

template <class Error, class Fn>
void throws(Fn operation) {
    try {
        operation();
    } catch (const Error&) {
        return;
    }
    throw std::runtime_error("IF-3 expected exception was not thrown");
}

bool same(const StepResult& a, const StepResult& b) {
    return a.count == b.count && a.n_entered == b.n_entered && a.n_exited == b.n_exited &&
           a.xor_h2 == b.xor_h2 && a.sum_h1 == b.sum_h1;
}

void lifecycle() {
    SharedResultProcessor processor(2);
    CanonicalEvent a{EventKind::entered, {-7, 0}};
    throws<std::logic_error>([&] { processor.accept(a); });
    throws<std::logic_error>([&] { processor.result(); });
    processor.begin();
    throws<std::logic_error>([&] { processor.begin(); });
    throws<std::logic_error>([&] { processor.reset(); });
    require(processor.accept(a));
    processor.abort();
    throws<std::logic_error>([&] { processor.finalize(); });
    processor.begin();
    require(same(processor.finalize(), {}));
    throws<std::logic_error>([&] { processor.finalize(); });
    throws<std::logic_error>([&] { processor.accept(a); });
    processor.reset();
    throws<std::logic_error>([&] { processor.result(); });

    for (auto bad : {CanonicalEvent{EventKind::entered, {-7, -7}},
                     CanonicalEvent{EventKind::exited, {-7}},
                     CanonicalEvent{static_cast<EventKind>(42), {-7, 0}},
                     a}) {
        processor.begin();
        processor.accept(a);
        throws<std::invalid_argument>([&] { processor.accept(bad); });
        throws<std::logic_error>([&] { processor.result(); });
        throws<std::logic_error>([&] { processor.finalize(); });
    }

    SharedResultProcessor reconcile(2, DuplicatePolicy::reconcile_global_events);
    reconcile.begin();
    require(reconcile.accept(a));
    require(!reconcile.accept(a));
    require(reconcile.accept({EventKind::exited, {-7, 0}}));
    require(reconcile.accept({EventKind::entered, {0, -7}}));
    const auto actual = reconcile.finalize();
    require(actual.count == 3 && actual.n_entered == 2 && actual.n_exited == 1);
    require(hex64(7) == "0000000000000007");
}

void partitions() {
    const StepIdentity identity{"case", 42, "original-Q", "IF2-map", 2, std::string(digest_version)};
    const std::vector<std::string> ids{"a", "b", "idle"};
    const std::string proof = "exclusive global embedding owner";
    std::mt19937 random(54);
    std::vector<CanonicalEvent> events;
    SharedResultProcessor sequential(2);
    sequential.begin();
    for (int64_t i = 0; i < 129; ++i) {
        events.push_back({i % 2 ? EventKind::entered : EventKind::exited, {i, -7}});
        sequential.accept(events.back());
    }
    const auto expected = sequential.finalize();
    for (int trial = 0; trial < 12; ++trial) {
        DigestAccumulator a(2), b(2);
        sequential.begin();
        std::shuffle(events.begin(), events.end(), random);
        for (const auto& event : events) {
            ((random() & 1) == 0 ? a : b).add_validated(event.kind, event.tuple);
            sequential.accept(event);
        }
        require(same(expected, sequential.finalize()));
        std::vector<PartialStepResult> parts{
            {identity, "a", proof, a.snapshot()}, {identity, "b", proof, b.snapshot()},
            {identity, "idle", proof, StepResult{}},
        };
        require(same(checked_digest_merge(identity, ids, proof, parts), expected));
        require(same(combine_disjoint(combine_disjoint(a.snapshot(), b.snapshot()), {}),
                     combine_disjoint(a.snapshot(), combine_disjoint({}, b.snapshot()))));
        std::reverse(parts.begin(), parts.end());
        require(same(checked_digest_merge(identity, ids, proof, parts), expected));
        require(same(checked_digest_merge(identity, {"b"}, proof, {parts[1]}), b.snapshot()));
        throws<std::invalid_argument>([&] { checked_digest_merge(identity, ids, "", parts); });
        auto bad = parts;
        bad.pop_back();
        throws<std::invalid_argument>([&] { checked_digest_merge(identity, ids, proof, bad); });
        bad = parts;
        bad.push_back(bad[1]);
        throws<std::invalid_argument>([&] { checked_digest_merge(identity, ids, proof, bad); });
        for (const auto change : {0, 1, 2, 3, 4, 5, 6, 7, 8}) {
            bad = parts;
            auto& part = bad[0];
            switch (change) {
            case 0: part.identity.update_index++; break;
            case 1: part.identity.case_id = "other"; break;
            case 2: part.identity.query_id = "variant"; break;
            case 3: part.identity.data_namespace = "local"; break;
            case 4: part.identity.version = "unknown"; break;
            case 5: part.finalized.reset(); break;
            case 6: part.ownership_contract.clear(); break;
            case 7: part.identity.arity++; break;
            case 8: part.partition_id = "unplanned"; break;
            }
            throws<std::invalid_argument>([&] { checked_digest_merge(identity, ids, proof, bad); });
        }
    }
    const auto max = std::numeric_limits<uint64_t>::max();
    require(combine_disjoint({1, 0, 1, max, 9}, {0, 1, 1, 2, 5}).sum_h1 == 1);
    throws<std::overflow_error>([&] { combine_disjoint({max, 0, max, max, 9}, {0, 1, 1, 2, 5}); });
    throws<std::invalid_argument>([&] { combine_disjoint({0, 0, 0, 1, 0}, {}); });
}

void print_result(const StepResult& result) {
    std::cout << result.n_entered << ' ' << result.n_exited << ' ' << result.count << ' '
              << hex64(result.sum_h1) << ' ' << hex64(result.xor_h2) << '\n';
}

void merge_test_transport() {
    const StepIdentity identity{"fixture", 0, "original-Q", "external IDs", 2, std::string(digest_version)};
    const std::string ownership = "fixture partitions supplied as disjoint exact lists";
    std::vector<PartialStepResult> parts;
    std::string worker;
    while (std::cin >> worker) {
        StepResult r;
        require(static_cast<bool>(std::cin >> r.n_entered >> r.n_exited >> r.count
                              >> std::hex >> r.sum_h1 >> r.xor_h2 >> std::dec));
        parts.push_back({identity, worker, ownership, r});
    }
    print_result(checked_digest_merge(identity, {"a", "b", "empty"}, ownership, parts));
}

void dump() {
    size_t arity, n;
    if (!(std::cin >> arity >> n)) throw std::invalid_argument("Missing fixture header");
    SharedResultProcessor p(arity);
    p.begin();
    for (size_t i = 0; i < n; ++i) {
        unsigned kind;
        std::vector<int64_t> tuple(arity);
        require(static_cast<bool>(std::cin >> kind));
        for (auto& id : tuple) require(static_cast<bool>(std::cin >> id));
        const auto k = static_cast<EventKind>(kind);
        p.accept({k, tuple});
        const auto hash = event_hashes(k, tuple);
        std::cout << hex64(hash.h1) << ' ' << hex64(hash.h2) << '\n';
    }
    print_result(p.finalize());
}

} // namespace

int main(int argc, char** argv) {
    try {
        if (argc > 1 && std::string_view(argv[1]) == "--merge") merge_test_transport();
        else if (argc > 1) dump();
        else {
            lifecycle();
            std::cout << "PASS lifecycle, exact duplicate policy, validation\n";
            partitions();
            std::cout << "PASS randomized partitions, integrity, overflow\n";
        }
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
