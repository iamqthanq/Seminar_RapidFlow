#!/usr/bin/env bash
# Open or show the ONE Draft PR into E2-Next for an already-pushed RF79+ feature.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/e2_next_policy_common.sh
[[ "$#" -eq 1 && "$1" =~ ^[1-9][0-9]*$ ]] || die "usage: bash scripts/open_issue_pr.sh <issue-number>"
issue="$1"
check_feature
check_base
remote_feature="$(git ls-remote --exit-code --heads origin "refs/heads/$branch")" || die "push the scoped feature branch first"
[[ "$remote_feature" == "$head"$'\t'"refs/heads/$branch" ]] || die "pushed feature HEAD does not match local HEAD"
[[ "$(gh issue view "$issue" -R "$repo" --json state --jq '.state')" == "OPEN" ]] || die "assigned Issue must be open"
issue_title="$(gh issue view "$issue" -R "$repo" --json title --jq '.title')"
existing="$(gh pr list -R "$repo" --state all --head "$branch" --limit 100 --json number,url,baseRefName,state --jq '.[] | [.number,.url,.baseRefName,.state] | @tsv')"
if [[ -n "$existing" ]]; then
  [[ "$existing" != *$'\n'* ]] || die "multiple prior PRs for this feature; owner review required"
  IFS=$'\t' read -r pr_num pr_url pr_base pr_state <<< "$existing"
  [[ "$pr_base" == "$base" ]] || die "prior PR #$pr_num targets $pr_base, not $base; owner review required"
  [[ "$pr_state" == "OPEN" ]] || die "prior PR #$pr_num is $pr_state; owner review required, do not duplicate"
  printf 'Existing PR: %s\n' "$pr_url"
  exit 0
fi
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
cat > "$tmp" <<EOF
## Issue
References #$issue — $issue_title

## Scope
- Work branch: $branch
- Target branch: $base (second-cycle integration; never QuangThang or main)
- What changed, why, and files affected: FILL IN BEFORE REVIEW

## Verification evidence
- Code/source SHA and environment: FILL IN
- Commands and input hashes: FILL IN
- Full attempted test matrix, pass/fail/timeout, raw log references: FILL IN
- Counts vs actual embedding enumeration semantics: FILL IN
- Unexpected results and known limitations: FILL IN

## Reviewer gate
Draft until independent correctness/evidence review and owner approval.
Do not merge this PR. Preserve main and QuangThang.
EOF
gh pr create -R "$repo" --draft --base "$base" --head "$branch" --title "$issue_title" --body-file "$tmp"
