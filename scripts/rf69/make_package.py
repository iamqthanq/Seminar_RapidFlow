#!/usr/bin/env python3
"""Assemble a new handoff from the immutable RF65 RC and pinned references."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from shutil import copy2, copytree
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT/"docs/release"
RC_ROOT = "RapidFlow_E2_Release_Candidate_RF65"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(path, digest):
    if sha(path) != digest:
        raise ValueError(f"checksum mismatch {path}")


def portable_doc(name, target, integration):
    def resolve(match):
        relative = (RELEASE / match[1]).resolve().relative_to(ROOT)
        return f"](https://github.com/iamqthanq/Seminar_RapidFlow/blob/{integration}/{relative.as_posix()})"

    body = (RELEASE / name).read_text()
    body = re.sub(r"\]\((\.\./[^)]+)\)", resolve, body)
    body = body.replace("](e2_freeze_manifest.json)", "](../RELEASE_IDENTITY.json)")
    body = body.replace("](e2_research_evidence_index.md)", "](../evidence_index/e2_research_evidence_index.md)")
    target.write_text(body)


def make(rc, folder, archive):
    freeze = json.loads((RELEASE/"e2_freeze_manifest.json").read_text())
    check(rc,freeze["original_rc"]["sha256"])
    if folder.exists() or archive.exists():
        raise ValueError("use new output paths")
    with TemporaryDirectory() as stage:
        with ZipFile(rc) as z:
            z.extractall(stage)
        original = Path(stage)/RC_ROOT
        check(original/"bin/rapidflow_apx_native", freeze["binary_sha256"])
        for line in (original/"SHA256SUMS").read_text().splitlines():
            digest, name = line.split("  ",1)
            check(original/name,digest)
        folder.mkdir()
        for name in ("bin","examples","expected"):
            copytree(original/name,folder/name)
        copy2(original/"BUILD_IDENTITY.json",folder)
        (folder/"bin/rapidflow_apx_native").chmod(0o755)
    fixtures = ROOT/"scripts/rf69/fixtures"
    typed = folder/"examples/TYPED_MIX"
    typed.mkdir()
    copy2(fixtures/"typed_mix_workload.json",typed/"workload.json")
    copy2(fixtures/"typed_mix_expected.json",folder/"expected/TYPED_MIX.json")
    for name in ("scripts","build","kaggle","interfaces","docs","evidence_index"):
        (folder/name).mkdir()
    copy2(rc,folder/"evidence_index")
    copy2(RELEASE/"e2_handoff_readme_vi.md",folder/"README_VI.md")
    copy2(RELEASE/"e2_freeze_manifest.json",folder/"RELEASE_IDENTITY.json")
    (folder/"CONFIGURATION.json").write_text(json.dumps(freeze["configuration"],indent=2)+"\n")
    for name, subdir in (("e2_final_freeze_decision.md", "docs"),
                         ("e2_research_evidence_index.md", "evidence_index")):
        portable_doc(name, folder/subdir/name, freeze["integration_commit"])
    for name in ("qualify_samples.py","check_admission.py"):
        copy2(ROOT/"scripts/rf69"/name,folder/"scripts")
    copy2(ROOT/"scripts/dstar_oracle.py",folder/"scripts")
    copy2(ROOT/"shared/if3/tests/reference.py",folder/"scripts")
    copy2(ROOT/"scripts/rf69/build_rf65.sh",folder/"build")
    copy2(RELEASE/"e2_kaggle_cpu.md",folder/"kaggle/README_VI.md")
    copy2(ROOT/"scripts/rf69/qualify_cpu.sh",folder/"kaggle")
    copy2(RELEASE/"e2_interfaces.md",folder/"interfaces")
    for name in ("IF3_CONTRACT.md","E2_INTEGRATION_GUIDE.md","IF4_PROVENANCE.md"):
        copy2(ROOT/"docs/if3"/name,folder/"interfaces")
    entries = sorted(p for p in folder.rglob("*") if p.is_file())
    (folder/"SHA256SUMS").write_text("".join(f"{sha(p)}  {p.relative_to(folder).as_posix()}\n" for p in entries))
    with ZipFile(archive,"x",compression=ZIP_DEFLATED,compresslevel=9) as z:
        for p in sorted([*entries,folder/"SHA256SUMS"]):
            z.write(p,"RapidFlow_E2_C1_Final_Handoff/"+p.relative_to(folder).as_posix())


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("rc","folder","archive"):
        cli.add_argument(key,type=lambda s:Path(s).resolve())
    args = cli.parse_args()
    make(args.rc,args.folder,args.archive)
