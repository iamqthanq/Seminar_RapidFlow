#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

usage() {
  printf 'Usage: %s {minimal|full} EVIDENCE NEW_OUTPUT\n       %s focused EVIDENCE NEW_OUTPUT CASE [CASE ...]\n' "$0" "$0" >&2
  exit 2
}

(( $# >= 3 )) || usage
scope=$1
evidence=$(realpath "$2")
out=$3
shift 3
plan="$evidence/registration/plan.json"

case "$scope" in
  minimal)
    (( $# == 0 )) || usage
    mkdir "$out"
    git diff --exit-code 7169af11637fa9c6300f9ed45196addcc48f72dd HEAD -- extensions tests shared baselines .githooks
    (cd "$evidence" && sha256sum -c --quiet SHA256SUMS)
    python3 scripts/check_e2_consolidation.py "$plan" "$evidence/consolidated" "$out/closure.json" --scope full
    python3 scripts/e2_consolidation.py analyze "$plan" "$evidence/consolidated" --scope full \
      --summary-output "$out/campaign-summary.json"
    cmp "$out/campaign-summary.json" "$evidence/consolidated/summary.json"
    python3 scripts/summarize_e2_consolidation.py "$plan" "$evidence/consolidated" "$evidence/observations" "$out/summary"
    for file in summary.json workloads.json interactions.json; do
      cmp "$out/summary/$file" "$evidence/derived/$file"
    done
    cmp docs/optimization/e2_next_optimization_gate.md "$evidence/decision.md"
    ;;
  focused)
    (( $# > 0 )) || usage
    mkdir "$out"
    python3 scripts/e2_consolidation.py run "$plan" "$out/campaign" --scope focused --cases "$@"
    python3 scripts/check_e2_consolidation.py "$plan" "$out/campaign" "$out/closure.json" --scope focused --cases "$@"
    ;;
  full)
    (( $# == 0 )) || usage
    mkdir "$out"
    python3 scripts/e2_consolidation.py run "$plan" "$out/campaign" --scope full
    python3 scripts/check_e2_consolidation.py "$plan" "$out/campaign" "$out/closure.json" --scope full
    ;;
  *) usage ;;
esac
