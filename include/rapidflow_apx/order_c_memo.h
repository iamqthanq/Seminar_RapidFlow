#ifndef RAPIDFLOW_APX_ORDER_C_MEMO_H
#define RAPIDFLOW_APX_ORDER_C_MEMO_H

#include "rapidflow_apx/m2_event_engine.h"

#include <algorithm>
#include <cstdint>
#include <limits>

namespace rapidflow_apx {

enum class OrderCMemoStatus { OFF, ACTIVE, A1_UNAVAILABLE, COMBINED_CAP, OPTIONAL_ALLOC };

struct OrderCMemoCounters {
    DiagnosticCounter callbacks, requests, hits, misses, cold_reads, hashes, probes, collisions;
    DiagnosticCounter capacity_bypasses, probe_bypasses, publications, touched_pushes;
    DiagnosticCounter reset_reservations, reset_touches, partial_read_aborts, accounting_units;
    uint32_t peak_occupancy = 0;
};

// One bounded table per engine, with contents scoped to one search callback.
class BoundedDegreeMemo {
public:
    static constexpr uint32_t slots = 512;
    static constexpr uint32_t capacity = 384;
    static constexpr uint32_t max_probes = 4;
    static constexpr uint32_t empty_key = std::numeric_limits<uint32_t>::max();

    static constexpr uint32_t hash(uint32_t key) noexcept {
        key = (key ^ (key >> 16)) * uint32_t{0x7FEB352D};
        key = (key ^ (key >> 15)) * uint32_t{0x846CA68B};
        return key ^ (key >> 16);
    }

    // Count requested bytes, the engine ownership handle and an allocator
    // allowance for all three allocations (A1 object, A1 array, M5 object).
    static constexpr uint64_t allocation_allowance = 3 * 32;
    static uint64_t admitted_bytes(uint32_t query_vertices) noexcept;

    BoundedDegreeMemo() noexcept {}
    BoundedDegreeMemo(const BoundedDegreeMemo&) = delete;
    BoundedDegreeMemo& operator=(const BoundedDegreeMemo&) = delete;

    class Scope {
    public:
        Scope(BoundedDegreeMemo* memo, OrderCWork* work) : memo_(memo) {
            if (!memo_) return;
            if (!work || memo_->active_ || memo_->table_.count != 0) {
                throw InvariantViolationException("ORDER-C memo callback lifecycle");
            }
            memo_->charge(*work);
            ++memo_->counters_.callbacks;
            memo_->active_ = true;
        }
        ~Scope() noexcept { if (memo_) memo_->clear(); }
        Scope(const Scope&) = delete;
        Scope& operator=(const Scope&) = delete;

    private:
        BoundedDegreeMemo* memo_;
    };

    template<class ReadExact>
    uint32_t read(uint32_t key, OrderCWork& work, ReadExact&& read_exact) {
        if (!active_ || key == empty_key) {
            throw InvariantViolationException("ORDER-C memo invalid scope or data ID");
        }
        ++counters_.requests;
        charge(work);
        ++counters_.hashes;
        uint32_t insertion = slots;
        const uint32_t home = hash(key) & (slots - 1);
        for (uint32_t offset = 0; offset < max_probes; ++offset) {
            const uint32_t index = (home + offset) & (slots - 1);
            charge(work);
            ++counters_.probes;
            const auto& entry = table_.entries[index];
            if (entry.key == key) {
                ++counters_.hits;
                return entry.degree;
            }
            if (entry.key == empty_key) {
                if (table_.count == capacity) ++counters_.capacity_bypasses;
                else insertion = index;
                break;
            }
            ++counters_.collisions;
            if (offset + 1 == max_probes) ++counters_.probe_bypasses;
        }
        ++counters_.misses;
        ++counters_.cold_reads;
        uint32_t degree;
        try {
            degree = read_exact();
        } catch (const WorkBudgetExceededException&) {
            ++counters_.partial_read_aborts;
            throw;
        }
        if (insertion != slots) {
            // Atomic charge for publication, touched append and noexcept reset.
            charge(work, 3);
            table_.entries[insertion] = {key, degree};
            table_.touched[table_.count++] = static_cast<uint16_t>(insertion);
            ++counters_.publications;
            ++counters_.touched_pushes;
            ++counters_.reset_reservations;
            counters_.peak_occupancy = std::max(counters_.peak_occupancy, uint32_t{table_.count});
        }
        return degree;
    }

    const OrderCMemoCounters& counters() const noexcept { return counters_; }
    static constexpr uint64_t table_bytes() noexcept { return sizeof(Table); }

private:
    friend struct OrderCMemoTestAccess;
    struct Slot { uint32_t key = empty_key; uint32_t degree; };
    struct Table {
        Slot entries[slots];
        uint16_t touched[capacity];
        uint16_t count = 0;
    };
    static_assert(sizeof(Slot) == 8);
    static_assert(sizeof(Table) == 4868);
    static_assert(slots <= std::numeric_limits<uint16_t>::max());

    void charge(OrderCWork& work, uint64_t units = 1) {
        work.charge(units);
        counters_.accounting_units += units;
    }

    void clear() noexcept {
        for (uint16_t i = 0; i < table_.count; ++i) {
            table_.entries[table_.touched[i]].key = empty_key;
        }
        counters_.reset_touches += table_.count;
        table_.count = 0;
        active_ = false;
    }

    Table table_;
    OrderCMemoCounters counters_;
    bool active_ = false;
};

inline uint64_t BoundedDegreeMemo::admitted_bytes(uint32_t query_vertices) noexcept {
    return OrderCScratch::accounted_bytes(query_vertices) + sizeof(BoundedDegreeMemo) +
           sizeof(std::unique_ptr<BoundedDegreeMemo>) + allocation_allowance;
}

} // namespace rapidflow_apx
#endif
