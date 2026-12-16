#!/usr/bin/env bash
# Rebuild the pinned RF65 sources, with one build job.
set -euo pipefail
repo=$(realpath "${1:?Seminar RapidFlow Git repository}")
upstream=$(realpath "${2:?Original RapidFlow Git repository}")
out=$(realpath -m "${3:?New build output directory}")
cm=${CMAKE_BIN:-cmake}
base=141b9e3d3b55db20b95070a88e543d3cb260baa4
tree=8194355b29d463c50a2d3b35d6d399122bbec701
pin=2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1
[[ $(git -C "$repo" rev-parse "$base^{tree}") == "$tree" ]]
[[ $(git -C "$upstream" rev-parse "$pin^{commit}") == "$pin" ]]
mkdir "$out"
mkdir "$out/source"
git -C "$repo" archive "$base" | tar -xf - -C "$out/source"
mkdir -p "$out/source/baselines/rapidflow/source"
git -C "$upstream" archive "$pin" | tar -xf - -C "$out/source/baselines/rapidflow/source"
{
  printf 'build_source=%s\nbuild_tree=%s\nupstream=%s\n' "$base" "$tree" "$pin"
  uname -a
  "${CXX:-c++}" --version
  "$cm" --version
  set -x
  "$cm" -S "$out/source/tests/native/rapidflow_apx_engines" -B "$out/build" \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS=-fstack-usage -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
  "$cm" --build "$out/build" --target rapidflow_apx_native -j1
  ldd "$out/build/rapidflow_apx_native"
} > "$out/build.log" 2>&1
sha256sum "$out/build/rapidflow_apx_native"
python3 - "$out" "$base" "$tree" "$pin" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

out, source, tree, upstream = sys.argv[1:]
root = Path(out)
binary = root / "build/rapidflow_apx_native"
receipt = dict(kind="RF65_SOURCE_REBUILD_CANDIDATE", build_source_commit=source,
               build_source_tree=tree, upstream_commit=upstream,
               binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
               build_log_sha256=hashlib.sha256((root / "build.log").read_bytes()).hexdigest())
(root / "REBUILD_IDENTITY.json").write_text(json.dumps(receipt, indent=2) + "\n")
PY
