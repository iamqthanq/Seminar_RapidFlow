#include "if3/result_processor.h"

#include <iostream>
#include <stdexcept>

int main() {
    using namespace if3;
    SharedResultProcessor left(2), right(2);
    left.begin();
    left.accept({EventKind::entered, {-7, 10}});
    right.begin();
    right.accept({EventKind::exited, {10, -7}});
    const StepIdentity id{"demo__k2__k0", 0, "original-query", "original-data", 2, std::string(digest_version)};
    const std::string ownership = "demo-explicit-disjoint-lists";
    const std::vector<PartialStepResult> parts{
        {id, "worker-a", ownership, left.finalize()},
        {id, "worker-b", ownership, right.finalize()},
    };
    const auto result = checked_digest_merge(id, {"worker-a", "worker-b"}, ownership, parts);
    std::cout << result.n_entered << ' ' << result.n_exited << ' ' << result.count << ' '
              << hex64(result.sum_h1) << ' ' << hex64(result.xor_h2) << '\n';
    try {
        checked_digest_merge(id, {"worker-a", "worker-b"}, ownership, {parts.front()});
    } catch (const std::invalid_argument& error) {
        std::cout << "Expected incomplete merge rejection: " << error.what() << '\n';
        return 0;
    }
    return 1;
}
