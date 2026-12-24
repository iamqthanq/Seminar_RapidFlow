#!/usr/bin/env bash
# Push only the current RF79+ feature to its same-name remote branch.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/e2_next_policy_common.sh
[[ "$#" -eq 0 ]] || die "usage: bash scripts/push_issue_branch.sh"
check_feature
check_base
printf 'Approved feature push: %s -> %s:%s (integration base %s)\n' "$branch" "$repo" "$branch" "$base"
git push --no-follow-tags --recurse-submodules=no origin "refs/heads/$branch:refs/heads/$branch"
