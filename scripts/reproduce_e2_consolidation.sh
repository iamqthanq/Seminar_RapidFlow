#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
scope=$1
evidence=$(realpath "$2")
out=$3
plan="$evidence/registration/plan.json"
mkdir "$out"
case "$scope" in
  minimal)
    git diff --exit-code 7169af11637fa9c6300f9ed45196addcc48f72dd HEAD -- extensions tests shared baselines .githooks
    (cd "$evidence" && sha256sum -c --quiet SHA256SUMS)
    python3 scripts/check_e2_consolidation.py "$plan" "$evidence/consolidated" "$out/closure.json"
    python3 scripts/summarize_e2_consolidation.py "$plan" "$evidence/consolidated" "$evidence/observations" "$out/summary"
    cmp "$out/summary/summary.json" "$evidence/derived/summary.json"
    cmp docs/optimization/e2_next_optimization_gate.md "$evidence/decision.md"
    ;;
  focused)
    python3 scripts/e2_consolidation.py run "$plan" "$out/campaign" --cases \
      diamond-approximate k33-adverse c5-adverse hub-long hub-rare-typed hub-single dense-output
    ;;
  full)
    python3 scripts/e2_consolidation.py run "$plan" "$out/campaign"
    ;;
  *) printf 'Usage: %s {minimal|focused|full} EVIDENCE NEW_OUTPUT\n' "$0" >&2; exit 2 ;;
esac
