#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mode=${1:?workflow}
root=$(realpath "${2:?sealed evidence root}")
out=${3:?new output path}
shift 3
out=$(realpath -m "$out")
[[ ! -e "$out" ]]
case "$out/" in
  "$root/"*) echo "Choose an output path outside the original evidence root" >&2; exit 2 ;;
esac
base=95da0cfb0a6df47e8382a58ddbd51965b948303c
git diff "$base" -- extensions tests | cmp - "$root/production.patch"
export PYTHONDONTWRITEBYTECODE=1
case "$mode" in
  minimal)
    mkdir "$out"
    (cd "$root" && sha256sum --quiet -c SHA256SUMS)
    python3 scripts/rf67_audit.py "$root" --controls "$out/negative-controls.json"
    python3 scripts/rf67_r1_controls.py "$root" "$out/r1-controls.json"
    python3 scripts/rf67_exports.py "$root" "$out/exports" > "$out/results.txt"
    cmp "$out/exports/results.json" "$root/exports/results.json"
    python3 scripts/rf67_r1_reconcile.py "$root" "$out/exports" "$out/reconciliation.json"
    ;;
  export)
    (cd "$root" && sha256sum --quiet -c SHA256SUMS)
    python3 scripts/rf67_exports.py "$root" "$out"
    ;;
  review-witnesses)
    (( $# == 1 ))
    python3 scripts/rf67_review_witnesses.py "$root" "$1" > "$out"
    ;;
  hybrid) python3 scripts/rf67_hybrid.py "$out" ;;
  native-controls)
    (( $# == 1 ))
    python3 scripts/rf67_native_controls.py "$root/candidate/rapidflow_apx_native" \
      "$root/san/rapidflow_apx_native" "$root/lsan.supp" "$1" "$out"
    ;;
  build)
    (( $# == 1 ))
    cmake_bin=$(realpath "$1")
    "$cmake_bin" -S tests/native/rapidflow_apx_engines -B "$out" \
      -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS=-fstack-usage -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
    "$cmake_bin" --build "$out" -j1 --target rapidflow_apx_native
    sha256sum "$out/rapidflow_apx_native"
    ;;
  focused)
    phase=${1:?phase}
    shift
    (( $# > 0 ))
    python3 scripts/rf67_campaign.py run "$root" "$phase" "$out" --cases "$@"
    python3 scripts/rf67_audit.py "$root" --phase "$phase" --folder "$out" --cases "$@"
    ;;
  screening|confirmation|holdout)
    phase=$mode
    case "$mode" in screening) phase=screen ;; confirmation) phase=confirm ;; esac
    python3 scripts/rf67_campaign.py run "$root" "$phase" "$out"
    python3 scripts/rf67_audit.py "$root" --phase "$phase" --folder "$out"
    ;;
  full)
    mkdir "$out"
    for phase in correct development-check screen confirm holdout-check holdout if3 profile preservation; do
      python3 scripts/rf67_campaign.py run "$root" "$phase" "$out/$phase"
      python3 scripts/rf67_audit.py "$root" --phase "$phase" --folder "$out/$phase"
    done
    ;;
  *) echo "Unknown workflow $mode" >&2; exit 2 ;;
esac
