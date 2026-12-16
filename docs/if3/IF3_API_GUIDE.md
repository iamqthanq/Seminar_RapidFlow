# Standalone IF-3 API

IF-3 requires a C++17 compiler, CMake 3.16 or newer and the C++ standard library. E1 can copy the self-contained `shared/if3` directory or add it as a subdirectory and link `if3::if3`. No RapidFlow, APX, graph, OpenSSL or Python dependency is needed by the library. Python is used only for verification.

```bash
cmake -S shared/if3 -B /tmp/if3-release -DCMAKE_BUILD_TYPE=Release
cmake --build /tmp/if3-release -j2
ctest --test-dir /tmp/if3-release --output-on-failure
python3 -B shared/if3/tests/check_known_answers.py /tmp/if3-release/if3_tests
/tmp/if3-release/if3_example
```

Include `if3/result_processor.h`. Construct `SharedResultProcessor(arity)` with the original query arity. For each update call `begin()`, then `accept({kind, canonical_tuple})` and `finalize()`. The finalized result is returned by value. `result()` references the last finalized result and is accessible only until a new update starts or the processor resets. Submit data by value or borrowed const reference for the duration of `accept`; the processor owns its exact duplicate keys. It retains keys for one active update only. `abort()` is noexcept and discards an active update. After abort, call `begin()` to retry from empty. `reset()` is valid only while inactive.

An invalid lifecycle call raises `std::logic_error`. Bad event shape/kind, noninjectivity and repeated events under the default policy raise `std::invalid_argument`; checked arithmetic raises `std::overflow_error`. An exception while accepting an event aborts the active processor so older partial results cannot be finalized accidentally. Allocation failure may propagate. `DuplicatePolicy::reconcile_global_events` returns false for an exact duplicate global event. A same-tuple different-kind event remains distinct.

`DigestAccumulator` is the low-level, allocation-free path for a caller with its own exact duplicate and injectivity checks. It checks arity, valid kind and count. `add_validated` is all-or-nothing on error. `snapshot()` is a staged summary and the caller is responsible for its transaction boundary. `hex64` provides exact IF-4 hash fields and may allocate. Format outside the timed processing path. `combine_disjoint` is pure checked arithmetic, while `checked_digest_merge` checks complete finalized partition envelopes against the coordinator context. See the compiled [standalone example](../../shared/if3/examples/e1_result_processor.cpp) and [wire vectors](../../shared/if3/tests/known_answers.json).

Each mutable processor or accumulator belongs to one caller at a time. Use one per worker or synchronize access externally. Independent processors and pure hash/merge calls share no mutable global state. Do not persist an in-memory C++ struct as a wire record.
