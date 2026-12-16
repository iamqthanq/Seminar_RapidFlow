#!/usr/bin/env bash
set -euo pipefail

if (( $# > 2 )); then
    echo "Usage: bash scripts/setup-upstream.sh [LOCAL_UPSTREAM_GIT [DESTINATION]]" >&2
    exit 2
fi

root=$(cd "$(dirname "$0")/.." && pwd)
pin=2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1
url=https://github.com/shixuansun/RapidFlow.git
manifest="$root/cmake/rapidflow-upstream.sha256"
destination=$(realpath -m "${2:-$root/deps/rapidflow}")

if [[ -e "$destination" ]]; then
    (cd "$destination"; sha256sum --strict -c "$manifest")
    exit
fi

mkdir -p "$(dirname "$destination")"
staging=$(mktemp -d "$(dirname "$destination")/.rapidflow.XXXXXX")
trap 'rm -rf -- "$staging"' EXIT

if (( $# == 0 )); then
    git init --quiet --bare "$staging/upstream.git"
    git -C "$staging/upstream.git" fetch --no-tags --depth=1 "$url" "$pin"
    upstream="$staging/upstream.git"
else
    upstream=$(realpath -e "$1")
fi

[[ $(git -C "$upstream" rev-parse --verify "$pin^{commit}") == "$pin" ]]
mapfile -t upstream_files < <(cut -c 67- "$manifest")
mkdir "$staging/source"
git -C "$upstream" archive "$pin" -- "${upstream_files[@]}" | tar -x -C "$staging/source"
(cd "$staging/source"; sha256sum --strict -c "$manifest")

mv --no-clobber -T "$staging/source" "$destination"
test ! -e "$staging/source"
printf 'Staged pinned RapidFlow dependencies in %s\n' "$destination"
