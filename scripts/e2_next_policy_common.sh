#!/usr/bin/env bash
# Shared, fail-closed checks for the RF79+ E2-Next workflow.
repo="iamqthanq/Seminar_RapidFlow"
base="E2-Next"
feature_re='^feature/rf(79|[89][0-9]|[1-9][0-9][0-9]+)-[a-z0-9][a-z0-9-]*$'
die() { echo "BLOCKED: $*" >&2; exit 1; }

check_feature() {
  branch="$(git symbolic-ref --quiet --short HEAD || true)"
  [[ "$branch" =~ $feature_re ]] || die "RF79+ feature branch required; current=$branch"
  for url in "$(git remote get-url origin)" "$(git remote get-url --push origin)"; do
    [[ "$url" == "https://github.com/$repo" || "$url" == "https://github.com/$repo.git" ]] || die "wrong origin repository"
  done
  [[ "$(git config --get core.hooksPath || true)" == ".githooks" && -x .githooks/pre-push ]] || die "required .githooks/pre-push must be installed and executable"
  [[ "$(git config --get push.default || true)" == "nothing" ]] || die "configure push.default=nothing"
  head="$(git rev-parse --verify HEAD)"
}

check_base() {
  local tracking live expected
  tracking="$(git rev-parse --verify "refs/remotes/origin/$base^{commit}")" || die "fetch/review origin/$base first"
  live="$(git ls-remote --exit-code --heads origin "refs/heads/$base")" || die "cannot verify live $base"
  expected="$tracking"$'\t'"refs/heads/$base"
  [[ "$live" == "$expected" ]] || die "origin/$base tracking ref is stale; fetch and review first"
  git merge-base --is-ancestor "$tracking" "$head" || die "feature is not based on current origin/$base; review/reconcile manually"
}
