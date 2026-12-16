#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 2 ]]; then
    printf 'Usage: %s UPSTREAM_GIT_REPOSITORY NEW_SOURCE_DIRECTORY\n' "$0" >&2
    exit 2
fi
release=$(cd "$(dirname "$0")" && pwd)
repository=$(git -C "$release" rev-parse --show-toplevel)
upstream=$(realpath -e "$1")
output=$(realpath -m "$2")
case "$output/" in
    "$repository/"*|"$upstream/"*)
        echo "Place the staged source outside both Git checkouts." >&2
        exit 2 ;;
esac

rf65=141b9e3d3b55db20b95070a88e543d3cb260baa4
rf65_tree=8194355b29d463c50a2d3b35d6d399122bbec701
upstream_pin=2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1
official_blob=916f12c2f4cfeb4b0023ca987e228b7fed19e257
[[ $(git -C "$repository" rev-parse "$rf65^{tree}") == "$rf65_tree" ]]
[[ $(git -C "$upstream" rev-parse "$upstream_pin^{commit}") == "$upstream_pin" ]]

apx=extensions/rapidflow_apx
headers=$apx/include/rapidflow_apx
native=tests/native/rapidflow_apx_engines/src
up=baselines/rapidflow/source
sources=(
    "$apx"/src/{typed_codec,authoritative_graph,tuple_sink,transaction_manager,query_plan,frontier_order,nlf_signatures,nlf_index,residual_nlf_state,m2_event_engine,streaming_engine,query_orbit_plan}.cpp
    "$headers"/{authoritative_graph,engine_counters,frontier_order,json_mini,m2_event_engine,neighbor_buffer_pool,nlf_index,nlf_signatures,profiler,query_orbit_plan,query_plan,residual_nlf_state,streaming_engine,transaction_manager,tuple_sink,typed_codec}.h
    "$native"/{main.cpp,harness_runner.cpp,harness_runner.h,native_input.cpp,native_input.h,if4_case_binding.h}
    shared/if3/include shared/if3/src
)
upstream_sources=(
    LICENSE graph/graph.cpp graph/graph.h configuration/config.h configuration/types.h
    utility/graphoperations.cpp utility/graphoperations.h
    utility/relation/global_edge_view.h utility/sparsepp
)

mkdir "$output"
mkdir -p "$output/$up"
git -C "$repository" archive "$rf65" -- "${sources[@]}" | tar -xf - -C "$output"
git -C "$upstream" archive "$upstream_pin" -- "${upstream_sources[@]}" | tar -xf - -C "$output/$up"
(
    cd "$output"
    git apply --check "$release/official-v2-if4.patch"
    git apply "$release/official-v2-if4.patch"
    [[ $(git hash-object "$native/harness_runner.cpp") == "$official_blob" ]]
    git apply --check "$release/standalone.patch"
    git apply "$release/standalone.patch"
    cp "$release"/{CMakeLists.txt,README.md,ALGORITHM.md,PROVENANCE.md} .
    cp -R "$release/examples" .
    find . -type f ! -name SOURCE_SHA256SUMS -print0 |
        LC_ALL=C sort -z | xargs -0 sha256sum > SOURCE_SHA256SUMS
)
printf 'Prepared source in %s\n' "$output"
