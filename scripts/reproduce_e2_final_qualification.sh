#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
base=141b9e3d3b55db20b95070a88e543d3cb260baa4
tree=8194355b29d463c50a2d3b35d6d399122bbec701
tool=scripts/verify_e2_final_qualification.py
mode=${1:?Expected build, minimal, focused, full, interfaces or package}
e=$(realpath "${2:?Expected evidence directory}")
out=${3:?Expected output directory}
shift 3

case "$mode" in
  build)
    cm=${CMAKE_BIN:-cmake}
    test "$(git -C baselines/rapidflow/source rev-parse HEAD)" = 2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1
    test "$(git rev-parse "$base^{tree}")" = "$tree"
    git diff --exit-code "$base" -- extensions tests shared baselines '**/CMakeLists.txt' '*.cmake'
    mkdir "$out"
    "$cm" -S tests/native/rapidflow_apx_engines -B "$out" -DCMAKE_BUILD_TYPE=Release \
      -DCMAKE_CXX_FLAGS=-fstack-usage -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
    "$cm" --build "$out" -j2 --target rapidflow_apx_native
    sha256sum "$out/rapidflow_apx_native"
    ;;
  minimal)
    mkdir "$out"
    (cd "$e" && sha256sum --quiet -c SHA256SUMS)
    test "$(git rev-parse "$base^{tree}")" = "$tree"
    git diff --exit-code "$base" -- extensions tests shared baselines '**/CMakeLists.txt' '*.cmake'
    python3 -B "$tool" audit "$e/plan" "$e/binaries.json" "$e/full" --scope full > "$out/summary.json"
    cmp "$out/summary.json" "$e/full-audit-final.json"
    python3 -B scripts/check_e2_final_qualification.py "$e/plan" "$e/binaries.json" "$e/full" "$out/controls.json"
    (cd "$e/package-extract/RapidFlow_E2_Release_Candidate_RF65" && sha256sum --quiet -c SHA256SUMS)
    ;;
  focused)
    (( $# > 0 ))
    python3 -B "$tool" run "$e/plan" "$e/binaries.json" "$out" --scope focused --cases "$@"
    ;;
  full)
    (( $# == 0 ))
    python3 -B "$tool" run "$e/plan" "$e/binaries.json" "$out" --scope full
    ;;
  interfaces)
    unset LD_PRELOAD
    mkdir "$out"
    out=$(realpath "$out")
    native="$e/release-a/rapidflow_apx_native"
    handoff="$e/handoff-original/ban_giao_IF4_IF5"
    timeout 300 python3 -B scripts/verify_if4_provenance.py --native "$native" --handoff "$handoff" \
      --evidence "$out/if4" --commit "$base" --tree "$tree"
    timeout 300 python3 -B scripts/verify_if4_ledger_reconciliation.py --fixture "$out/if4" \
      --evidence "$out/if5" --mutations "$out/if5-mutations"
    python3 -B scripts/verify_e2_final_boundaries.py "$native" "$out/if4" "$out/supplement"
    ;;
  package)
    mkdir "$out"
    out=$(realpath "$out")
    sha256sum --quiet -c "$e/package-archive.sha256"
    unzip -q "$e/RapidFlow_E2_RC_RF65_141b9e3.zip" -d "$out"
    pkg="$out/RapidFlow_E2_Release_Candidate_RF65"
    (cd "$pkg" && sha256sum --quiet -c SHA256SUMS && ldd bin/rapidflow_apx_native)
    (cd /tmp && python3 "$pkg/scripts/run_e2_rc_samples.py" "$out/samples")
    ;;
  *) exit 2 ;;
esac
