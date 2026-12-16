# Reference and candidate identity

The reference is the E2 v2 binary pinned by Official Approval v2 and Kit v11.

| Artifact | Identity |
|---|---|
| Official E2 v2 package manifest | `2435c9470f6de18a34462b31cf5fe5442b184b2c559aec8a132d5988d36faf02` |
| Official E2 v2 executable SHA-256 | `2eaffb96895acd5de88285287830d4e5cc3486ee10598d948d50ceebe8c3a9a0` |
| RF65 baseline commit | `141b9e3d3b55db20b95070a88e543d3cb260baa4` |
| RF65 tree | `8194355b29d463c50a2d3b35d6d399122bbec701` |
| E2 v2 source tree after the approved IF-4 patch | `6eabe75653642930c5dd739fe5d225a7edb78484` |
| E2 v2 declared Git commit | `7d6e5e3f4ddd71d58d82aae1af97e62209caa8e2` |
| RapidFlow upstream commit | `2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1` |
| Kit v11 manifest | `91c23aa1e1c5a3829dea192d0b001edb4bb0dcd7ab68bd50d7a268a9a96f38f8` |
| Approval v2 JSON | `3d478fd3375b2c5d6f7468b6221c1b8a45f099f6118c90f2fc42b4fddfac51dd` |

RF65 plus the approved IF-4 patch reproduces the complete declared v2 source tree. A verification build using GCC 13.3 and an embedded source-path mapping matched the official E2 v2 executable byte-for-byte. The historical build receipt is unavailable. Replaying patch author and committer metadata produced a different Git commit object with the same tree. These are separate identities.

The standalone assembly exports the verified RF65 inputs, verifies the patched `harness_runner.cpp` blob and then applies `standalone.patch`. The latter controls the public CLI and excludes M1 dispatch and test entrypoints from the product target. It carries no search-core changes. The installable artifact has its own build identity and qualification evidence.

## Public source layout

This tree materializes the production C++ files from RF71 commit `87408de1861a61ea5da363d3fcb07aeac28953ea`. The C1 implementation is preserved across path changes. The only C++ source delta removes the unreferenced M1-only query variant generator and its declarations from the shared query planner. Query construction, edge connectivity and the C1 search implementation are unchanged. The [source checksums](SOURCE_SHA256SUMS) cover them. The public build reads these files directly.

| RF71 recipe input | SHA-256 |
|---|---|
| `official-v2-if4.patch` | `95774f192230c471a4889005b39c33a9943b41c7cacb649021b72ab10c82a001` |
| `standalone.patch` | `bce93cd9040ae79553e8d392de26d137db8f1b7bf6e909f99864b866713ab667` |
| RF71 standalone Linux x86-64 executable | `298cc06735eff2eded6c197affa8d5ef95d6053c6a87c026665fbe4357f638ad` |

The IF-4 patch produces `harness_runner.cpp` Git blob `916f12c2f4cfeb4b0023ca987e228b7fed19e257` before the standalone patch. The recipe is preserved in [merged PR #72](https://github.com/iamqthanq/Seminar_RapidFlow/pull/72). The [dependency guide](DEPENDENCIES.md) identifies what to fetch and how to verify the pinned upstream subset.
