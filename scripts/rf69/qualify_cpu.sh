#!/usr/bin/env bash
# Start from a team-provided ZIP and an independently supplied archive digest.
set -euo pipefail
zip=$(realpath "${1:?Handoff ZIP}")
digest=${2:?Expected SHA-256 from handoff receipt}
out=$(realpath -m "${3:?Fresh output directory}")
[[ "$digest" =~ ^[0-9a-f]{64}$ ]]
printf '%s  %s\n' "$digest" "$zip" | sha256sum --strict -c -
mkdir "$out"
unzip -q "$zip" -d "$out/extract"
pkg="$out/extract/RapidFlow_E2_C1_Final_Handoff"
(cd "$pkg" && sha256sum --quiet -c SHA256SUMS)
chmod u+x "$pkg/bin/rapidflow_apx_native"
python3 -B "$pkg/scripts/qualify_samples.py" "$out/samples"
python3 -B "$pkg/scripts/check_admission.py" "$pkg" "$out/samples" "$out/controls.json"
