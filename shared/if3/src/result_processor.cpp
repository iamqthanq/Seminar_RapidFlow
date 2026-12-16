#include "if3/result_processor.h"

#include <limits>
#include <stdexcept>
#include <tuple>
#include <unordered_set>

namespace if3 {
namespace {

uint64_t rotate(uint64_t x, unsigned bits) noexcept {
    return (x << bits) | (x >> (64 - bits));
}

class SipHash24 {
public:
    SipHash24(uint64_t k0, uint64_t k1) noexcept
        : a_(0x736f6d6570736575ULL ^ k0), b_(0x646f72616e646f6dULL ^ k1),
          c_(0x6c7967656e657261ULL ^ k0), d_(0x7465646279746573ULL ^ k1) {}

    void word(uint64_t m) noexcept {
        d_ ^= m;
        round();
        round();
        a_ ^= m;
    }

    uint64_t finish(uint64_t byte_size) noexcept {
        word(byte_size << 56);
        c_ ^= 0xff;
        for (unsigned i = 0; i < 4; ++i) round();
        return a_ ^ b_ ^ c_ ^ d_;
    }

private:
    void round() noexcept {
        a_ += b_;
        b_ = rotate(b_, 13) ^ a_;
        a_ = rotate(a_, 32);
        c_ += d_;
        d_ = rotate(d_, 16) ^ c_;
        a_ += d_;
        d_ = rotate(d_, 21) ^ a_;
        c_ += b_;
        b_ = rotate(b_, 17) ^ c_;
        c_ = rotate(c_, 32);
    }

    uint64_t a_, b_, c_, d_;
};

uint64_t checked_add(uint64_t a, uint64_t b) {
    if (b > std::numeric_limits<uint64_t>::max() - a) {
        throw std::overflow_error("IF-3 event count overflow");
    }
    return a + b;
}

void check_stats(const StepResult& r) {
    if (checked_add(r.n_entered, r.n_exited) != r.count ||
        (r.count == 0 && (r.sum_h1 != 0 || r.xor_h2 != 0))) {
        throw std::invalid_argument("IF-3 inconsistent digest stats");
    }
}

bool same_identity(const StepIdentity& a, const StepIdentity& b) {
    const auto fields = [](const StepIdentity& x) {
        return std::tie(x.case_id, x.update_index, x.query_id, x.data_namespace, x.arity, x.version);
    };
    return fields(a) == fields(b);
}

} // namespace

EventHashes event_hashes(EventKind kind, const std::vector<int64_t>& tuple) {
    if (kind != EventKind::entered && kind != EventKind::exited) {
        throw std::invalid_argument("IF-3 unknown event kind");
    }
    if (tuple.empty()) throw std::invalid_argument("IF-3 empty tuple");
    SipHash24 first(0x0706050403020100ULL, 0x0f0e0d0c0b0a0908ULL);
    SipHash24 second(0x1716151413121110ULL, 0x1f1e1d1c1b1a1918ULL);
    const auto feed = [&](uint64_t value) noexcept {
        first.word(value);
        second.word(value);
    };
    feed(0x0000000145334649ULL | (static_cast<uint64_t>(kind) << 40));
    feed(tuple.size());
    for (const int64_t id : tuple) feed(static_cast<uint64_t>(id));
    const auto bytes = 16 + 8 * static_cast<uint64_t>(tuple.size());
    return {first.finish(bytes), second.finish(bytes)};
}

std::string hex64(uint64_t word) {
    std::string result(16, '0');
    constexpr char digits[] = "0123456789abcdef";
    for (size_t i = result.size(); i != 0; --i) {
        result[i - 1] = digits[word & 15];
        word >>= 4;
    }
    return result;
}

DigestAccumulator::DigestAccumulator(size_t arity) : arity_(arity) {
    if (arity == 0) throw std::invalid_argument("IF-3 arity must be positive");
}

void DigestAccumulator::add_validated(EventKind kind, const std::vector<int64_t>& tuple) {
    if (tuple.size() != arity_) throw std::invalid_argument("IF-3 wrong arity");
    const auto next = checked_add(result_.count, 1);
    const auto hashes = event_hashes(kind, tuple);
    result_.count = next;
    // The individual count is <= old total, so successful total increment bounds both.
    ++(kind == EventKind::entered ? result_.n_entered : result_.n_exited);
    result_.sum_h1 += hashes.h1;
    result_.xor_h2 ^= hashes.h2;
}

SharedResultProcessor::SharedResultProcessor(size_t arity, DuplicatePolicy policy)
    : arity_(arity), policy_(policy) {
    if (arity == 0 || (policy != DuplicatePolicy::reject && policy != DuplicatePolicy::reconcile_global_events)) {
        throw std::invalid_argument("IF-3 invalid processor configuration");
    }
}

void SharedResultProcessor::begin() {
    if (state_ == State::active) throw std::logic_error("IF-3 update already active");
    active_.emplace(arity_);
    state_ = State::active;
}

bool SharedResultProcessor::accept(const CanonicalEvent& event) {
    if (state_ != State::active) throw std::logic_error("IF-3 no active update");
    try {
        if (event.tuple.size() != arity_) throw std::invalid_argument("IF-3 wrong arity");
        const std::unordered_set<int64_t> ids(event.tuple.begin(), event.tuple.end());
        if (ids.size() != arity_) throw std::invalid_argument("IF-3 non-injective mapping");
        if (!seen_.emplace(event.kind, event.tuple).second) {
            if (policy_ == DuplicatePolicy::reconcile_global_events) return false;
            throw std::invalid_argument("IF-3 duplicate event");
        }
        active_->add_validated(event.kind, event.tuple);
        return true;
    } catch (...) {
        abort();
        throw;
    }
}

StepResult SharedResultProcessor::finalize() {
    if (state_ != State::active) throw std::logic_error("IF-3 no active update");
    result_ = active_->snapshot();
    active_.reset();
    seen_.clear();
    state_ = State::finalized;
    return result_;
}

void SharedResultProcessor::abort() noexcept {
    if (state_ != State::active) return;
    active_.reset();
    seen_.clear();
    state_ = State::aborted;
}

void SharedResultProcessor::reset() {
    if (state_ == State::active) throw std::logic_error("IF-3 abort active update before reset");
    result_ = {};
    state_ = State::idle;
}

const StepResult& SharedResultProcessor::result() const {
    if (state_ != State::finalized) throw std::logic_error("IF-3 no finalized result");
    return result_;
}

StepResult combine_disjoint(const StepResult& a, const StepResult& b) {
    check_stats(a);
    check_stats(b);
    return {checked_add(a.n_entered, b.n_entered), checked_add(a.n_exited, b.n_exited),
            checked_add(a.count, b.count), a.sum_h1 + b.sum_h1, a.xor_h2 ^ b.xor_h2};
}

StepResult checked_digest_merge(const StepIdentity& identity,
                                const std::vector<std::string>& expected,
                                std::string_view ownership_contract,
                                const std::vector<PartialStepResult>& partials) {
    if (identity.case_id.empty() || identity.query_id.empty() || identity.data_namespace.empty() ||
        identity.arity == 0 || identity.version != digest_version ||
        ownership_contract.empty() || expected.empty()) {
        throw std::invalid_argument("IF-3 missing or invalid merge context");
    }
    std::set<std::string> pending(expected.begin(), expected.end());
    if (pending.size() != expected.size() || pending.count("")) {
        throw std::invalid_argument("IF-3 invalid expected partition list");
    }
    StepResult result{};
    for (const auto& part : partials) {
        if (!same_identity(identity, part.identity) || part.ownership_contract != ownership_contract ||
            !part.finalized || pending.erase(part.partition_id) != 1) {
            throw std::invalid_argument("IF-3 wrong context, unfinished, repeated or unexpected partition");
        }
        result = combine_disjoint(result, *part.finalized);
    }
    if (!pending.empty()) throw std::invalid_argument("IF-3 missing partition");
    return result;
}

} // namespace if3
