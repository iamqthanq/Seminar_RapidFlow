#!/usr/bin/env python3
"""Build a portable directory layout for the locally qualified RF65 Linux RC."""
import argparse
from pathlib import Path
import shutil
import subprocess
import zipfile

from verify_e2_final_qualification import SOURCE, UPSTREAM
from verify_if3 import summarize
from verify_native_graph_input import load, m0_steps, save, sha

ROOT = Path(__file__).resolve().parents[1]


def create(plan, binary, pins_path, package, archive):
    pins = load(pins_path)
    pin = pins["release-a"]
    if sha(binary) != pin["sha256"] or pin["source"] != list(SOURCE):
        raise ValueError("release binary or source pin mismatch")
    package.mkdir()
    (package / "bin").mkdir()
    (package / "scripts").mkdir()
    (package / "expected").mkdir()
    shutil.copy2(binary, package / "bin/rapidflow_apx_native")
    shutil.copy2(ROOT / "docs/optimization/e2_handoff_guide.md", package / "README.md")
    shutil.copy2(ROOT / "scripts/run_e2_rc_samples.py", package / "scripts/run_e2_rc_samples.py")
    example_root = package / "examples"
    example_root.mkdir()
    for case in ("SPARSE_RAW_rev", "T3_k1_rev", "UNICODE_EXACT", "unchanged_boundary"):
        folder = example_root / case
        folder.mkdir()
        source = plan / case
        shutil.copy2(source / "workload.json", folder / "workload.json")
        if case == "SPARSE_RAW_rev":
            for name in ("data.graph", "query.graph", "stream.update"):
                shutil.copy2(source / name, folder / name)
            # Preserve paths used by the native managed loader, omitting converter logs.
            dataset = source / "managed/dataset"
            shutil.copytree(dataset, folder / "dataset")
            for manifest in (folder / "dataset/runs").glob("*/manifest.json"):
                metadata = load(manifest)
                # This converter provenance field records the original file.
                # The packaged workload preserves those bytes at a relative path.
                metadata["source"]["path"] = "../../../workload.json"
                if sha(folder / "workload.json") != metadata["source"]["input_raw_sha256"]:
                    raise ValueError("managed source provenance mismatch")
                save(manifest, metadata)
        query, _, steps = m0_steps(load(folder / "workload.json"))
        expected = []
        for _, delta, _, _ in steps:
            events = [(1, t) for t in sorted(delta.entered)] + [(2, t) for t in sorted(delta.exited)]
            expected.append(dict(entered_tuples=sorted(delta.entered), exited_tuples=sorted(delta.exited),
                                 if3=summarize(events)))
        save(package / "expected" / f"{case}.json", dict(query_canonical_order=query, steps=expected))
    save(package / "SOURCE_IDENTITY.json", dict(engine="E2", qualification_issue=65,
         release_status="RELEASE_CANDIDATE", source_commit=SOURCE[0], source_tree=SOURCE[1],
         upstream_commit=UPSTREAM, configuration="C1_DM_B_LEGACY",
         digest_version="if3-siphash24-le-v1", official_measurement_authorized=False))
    dep = subprocess.run(["ldd", str(binary)], capture_output=True, text=True, check=True)
    dependencies = [" ".join(line.split()[:3]) for line in dep.stdout.splitlines()]
    save(package / "BUILD_IDENTITY.json", dict(sha256=pin["sha256"], bytes=binary.stat().st_size,
         platform="Linux x86-64", dependencies=dependencies,
         flags="-DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS=-fstack-usage"))
    manifest = "".join(f"{sha(path)}  {path.relative_to(package)}\n"
                       for path in sorted(package.rglob("*")) if path.is_file())
    (package / "SHA256SUMS").write_text(manifest)
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as zipped:
        for path in sorted(package.rglob("*")):
            if path.is_file():
                zipped.write(path, path.relative_to(package.parent))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("plan", "binary", "pins", "package", "archive"):
        cli.add_argument(key, type=lambda p: Path(p).resolve())
    args = cli.parse_args()
    create(args.plan, args.binary, args.pins, args.package, args.archive)
