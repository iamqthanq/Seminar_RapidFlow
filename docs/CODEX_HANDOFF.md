# Contributor handoff

Read [AGENTS.md](../AGENTS.md), [GEMINI.md](../GEMINI.md) and [the branch policy](BRANCH_POLICY.md) before working on this repository.

From RF79 onward, **E2-Next** is the second-cycle integration branch. Derive each approved feature from a freshly verified E2-Next tip and open one linked Draft PR into E2-Next; never directly push or merge integration branches. QuangThang and main remain preserved first-cycle and public-release references, respectively. RF78 (#77) is paused; RF79 (#78) is an independent ORDER-C investigation. Local research gates do not authorize new source implementation.

The public tree builds the frozen RapidFlow-APX E2 v2 C1 configuration at its release pin. See [the build and usage guide](../README.md), [the algorithm contract](ALGORITHM.md) and [source provenance](PROVENANCE.md). Historical research workspace, prototype engines, experimental harnesses and independent correctness tools remain at the archived [QuangThang revision](https://github.com/iamqthanq/Seminar_RapidFlow/tree/a9d248183d11d0cb2baf29d49492b54c6a436614). Use them from an isolated pinned checkout for independent verification. Keep reconstructed Official source/ELF identity separate from the E2-Next integration base; do not import staged reconstruction diffs, checkpoints or raw benchmark artifacts into feature commits.
