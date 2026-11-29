"""
RF40-R1 RED-BEFORE-GREEN Regression Tests targeting Findings F01..F08.
Originally executed against reviewed commit e0ea7e2abfbbdc7594646775865f46a5d1a35468
to prove failure before applying R1 remediation, then verified PASS after R1 fixes.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from converter_codec import sha256_hex  # noqa: E402


def _cli(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "convert_graph_format.py"), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _vci(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "verify_converter_independent.py"), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _apx_doc(*, k=1, edges=5, extra=None):
    q_edges = [
        {"u": 0, "v": 1, "label": 1}, {"u": 1, "v": 2, "label": 1},
        {"u": 2, "v": 3, "label": 1}, {"u": 3, "v": 0, "label": 1},
        {"u": 0, "v": 2, "label": 1},
    ]
    g_verts = [{"id": i, "label": 1} for i in range(max(6, edges + 2))]
    g_edges = [{"u": 0, "v": i + 1, "label": 1} for i in range(edges)]
    doc = {
        "case_id": "r1_case",
        "k": k,
        "query": {"vertices": [{"id": i, "label": 1} for i in range(4)], "edges": q_edges},
        "initial_graph": {"vertices": g_verts, "edges": g_edges},
        "updates": [{"op": "+", "u": 1, "v": 2, "label": 1}],
    }
    if extra:
        doc.update(extra)
    return doc


class TestRF40R1Findings(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rf40_r1_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_f01_raw_registration_codec_consistency(self):
        """RF40-F01: register-dataset must never emit a mismatched remapped codec or lying identity."""
        dg = self.tmp / "data.graph"
        qg = self.tmp / "query.graph"
        sg = self.tmp / "stream.update"
        dg.write_text("v 0 10\nv 1 10\nv 2 10\ne 0 1 20\n", encoding="ascii")
        qg.write_text("v 0 10\nv 1 10\ne 0 1 20\n", encoding="ascii")
        sg.write_text("e 1 2 20\n", encoding="ascii")

        # 1) --no-preserve-numeric-codes on by-reference register-dataset MUST fail (cannot remap raw text)
        out_bad = self.tmp / "reg_nopreserve"
        cp = _cli([
            "register-dataset",
            "--data-graph", str(dg), "--query-graph", str(qg), "--stream", str(sg),
            "--k", "0", "--output-dir", str(out_bad),
            "--no-preserve-numeric-codes", "--native-strict",
        ])
        self.assertNotEqual(cp.returncode, 0, msg=f"RF40-F01 REPRODUCED: exit 0 on --no-preserve-numeric-codes: {cp.stdout}")

        # 2) Valid raw registration MUST record code==value (20 -> 20, 10 -> 10) AND numeric_preserved=True
        out_ok = self.tmp / "reg_preserve"
        cp_ok = _cli([
            "register-dataset",
            "--data-graph", str(dg), "--query-graph", str(qg), "--stream", str(sg),
            "--k", "0", "--output-dir", str(out_ok), "--native-strict",
        ])
        self.assertEqual(cp_ok.returncode, 0, msg=cp_ok.stderr)
        codec = json.loads((out_ok / "codec.json").read_text(encoding="utf-8"))
        self.assertTrue(codec["numeric_preserved"])
        self.assertIn([20, "int", 20], codec["edge_label_mapping"]["entries"])
        self.assertIn([10, "int", 10], codec["vertex_label_mapping"]["entries"])

        # 3) Sparse raw IDs in register-dataset (like pilot_c): non-strict must NOT lie with explicit_list dense=0..N-1!
        dg_sp = self.tmp / "sparse_data.graph"
        dg_sp.write_text("v 10 1\nv 20 1\ne 10 20 2\n", encoding="ascii")
        out_sp = self.tmp / "reg_sparse"
        cp_sp = _cli(["register-dataset", "--data-graph", str(dg_sp), "--output-dir", str(out_sp)])
        self.assertEqual(cp_sp.returncode, 0, msg=cp_sp.stderr)
        codec_sp = json.loads((out_sp / "codec.json").read_text(encoding="utf-8"))
        self.assertNotEqual(
            codec_sp["data_vertex_mapping"]["kind"], "explicit_list",
            msg="RF40-F01 REPRODUCED: sparse raw text falsely mapped via dense explicit_list",
        )

    def test_f02_stream_numeric_validation_in_register_dataset(self):
        """RF40-F02: stream negative labels, > uint32, and reserved sentinels must be rejected."""
        dg = self.tmp / "data.graph"
        qg = self.tmp / "query.graph"
        dg.write_text("v 0 1\nv 1 1\nv 2 1\ne 0 1 1\n", encoding="ascii")
        qg.write_text("v 0 1\nv 1 1\ne 0 1 1\n", encoding="ascii")

        for idx, bad_lbl in enumerate(["-5", "4294967296", "4294967295", "4294967294"]):
            sg = self.tmp / f"bad_stream_{idx}.update"
            sg.write_text(f"e 1 2 {bad_lbl}\n", encoding="ascii")
            cp = _cli([
                "register-dataset",
                "--data-graph", str(dg), "--query-graph", str(qg), "--stream", str(sg),
                "--k", "0", "--output-dir", str(self.tmp / f"out_{idx}"), "--native-strict",
            ])
            self.assertNotEqual(cp.returncode, 0, msg=f"RF40-F02 REPRODUCED on stream label {bad_lbl}: {cp.stdout}")

    def test_f03_execution_config_max_work_and_booleans(self):
        """RF40-F03: native-strict rejects invalid max_work / execution flags; archival marks incompatible."""
        bad_configs = [
            {"max_work": "bad"},
            {"max_work": True},
            {"max_work": 1.5},
            {"max_work": 0},
            {"max_work": -10},
            {"max_work": (1 << 63)},
            {"continue_on_error": "yes"},
            {"allow_recovery": 1},
        ]
        for idx, cfg in enumerate(bad_configs):
            sp = self.tmp / f"bad_cfg_{idx}.json"
            sp.write_text(json.dumps(_apx_doc(extra=cfg)), encoding="utf-8")
            cp_strict = _cli([
                "json-to-graph", "--input", str(sp),
                "--output-dir", str(self.tmp / f"strict_{idx}"), "--native-strict",
            ])
            self.assertNotEqual(cp_strict.returncode, 0, msg=f"RF40-F03 REPRODUCED for {cfg}: {cp_strict.stdout}")

            cp_arch = _cli(["json-to-graph", "--input", str(sp), "--output-dir", str(self.tmp / f"arch_{idx}")])
            self.assertEqual(cp_arch.returncode, 0, msg=cp_arch.stderr)
            res = json.loads(cp_arch.stdout)
            self.assertFalse(res["compatibility"]["apx_native"]["direct_selected_workload_label_and_numeric_compatible"], msg=cfg)
            self.assertFalse(res["compatibility"]["apx_native"]["execution_config_valid"], msg=cfg)

        # Positive control: valid max_work=500000 and missing max_work pass --native-strict
        for tag, extra in (("valid_mw", {"max_work": 500000}), ("missing_mw", None)):
            sp = self.tmp / f"ok_{tag}.json"
            sp.write_text(json.dumps(_apx_doc(extra=extra)), encoding="utf-8")
            cp = _cli(["json-to-graph", "--input", str(sp), "--output-dir", str(self.tmp / f"ok_{tag}"), "--native-strict"])
            self.assertEqual(cp.returncode, 0, msg=cp.stderr)

    def test_f04_manifest_and_codec_schema_integrity(self):
        """RF40-F04: deleting codec_json digest or unknown manifest/codec schema or dup keys must fail."""
        dg = self.tmp / "data.graph"
        qg = self.tmp / "query.graph"
        sg = self.tmp / "stream.update"
        dg.write_text("v 0 1\nv 1 1\nv 2 1\ne 0 1 1\n", encoding="ascii")
        qg.write_text("v 0 1\nv 1 1\ne 0 1 1\n", encoding="ascii")
        sg.write_text("e 1 2 1\n", encoding="ascii")
        base_reg = self.tmp / "reg_base"
        self.assertEqual(_cli([
            "register-dataset", "--data-graph", str(dg), "--query-graph", str(qg), "--stream", str(sg),
            "--k", "0", "--output-dir", str(base_reg),
        ]).returncode, 0)

        # Case A: delete file_sha256.codec_json
        ca = self.tmp / "case_a"
        shutil.copytree(base_reg, ca)
        man_a = json.loads((ca / "manifest.json").read_text(encoding="utf-8"))
        del man_a["file_sha256"]["codec_json"]
        (ca / "manifest.json").write_text(json.dumps(man_a), encoding="utf-8")
        self.assertNotEqual(_cli(["graph-to-json", "--input-dir", str(ca), "--output", str(self.tmp / "out_a.json")]).returncode, 0,
                            msg="RF40-F04 Case A REPRODUCED: missing codec_json digest bypassed")

        # Case B: manifest_schema = "unknown"
        cb = self.tmp / "case_b"
        shutil.copytree(base_reg, cb)
        man_b = json.loads((cb / "manifest.json").read_text(encoding="utf-8"))
        man_b["manifest_schema"] = "unknown"
        (cb / "manifest.json").write_text(json.dumps(man_b), encoding="utf-8")
        self.assertNotEqual(_cli(["graph-to-json", "--input-dir", str(cb), "--output", str(self.tmp / "out_b.json")]).returncode, 0,
                            msg="RF40-F04 Case B REPRODUCED: unknown manifest_schema accepted")

        # Case C: codec_schema = "unknown" with matching updated checksum
        cc = self.tmp / "case_c"
        shutil.copytree(base_reg, cc)
        cod_c = json.loads((cc / "codec.json").read_text(encoding="utf-8"))
        cod_c["codec_schema"] = "unknown"
        c_bytes = json.dumps(cod_c).encode("utf-8")
        (cc / "codec.json").write_bytes(c_bytes)
        man_c = json.loads((cc / "manifest.json").read_text(encoding="utf-8"))
        c_sha = sha256_hex(c_bytes)
        man_c["file_sha256"]["codec_json"] = c_sha
        man_c["codec_sha256"] = c_sha
        (cc / "manifest.json").write_text(json.dumps(man_c), encoding="utf-8")
        self.assertNotEqual(_cli(["graph-to-json", "--input-dir", str(cc), "--output", str(self.tmp / "out_c.json")]).returncode, 0,
                            msg="RF40-F04 Case C REPRODUCED: unknown codec_schema accepted")

        # Case D: duplicate JSON keys inside codec.json
        cd = self.tmp / "case_d"
        shutil.copytree(base_reg, cd)
        dup_bytes = b'{"codec_schema":"rf40-codec-v1","codec_schema":"rf40-codec-v1"}'
        (cd / "codec.json").write_bytes(dup_bytes)
        man_d = json.loads((cd / "manifest.json").read_text(encoding="utf-8"))
        man_d["file_sha256"]["codec_json"] = sha256_hex(dup_bytes)
        (cd / "manifest.json").write_text(json.dumps(man_d), encoding="utf-8")
        self.assertNotEqual(_cli(["graph-to-json", "--input-dir", str(cd), "--output", str(self.tmp / "out_d.json")]).returncode, 0,
                            msg="RF40-F04 Case D REPRODUCED: duplicate keys in codec.json accepted")

    def test_f05_independent_verifier_codec_hash_and_schema(self):
        """RF40-F05: verify_converter_independent.py must verify codec SHA-256 & manifest/codec schema."""
        sp = self.tmp / "src.json"
        sp.write_text(json.dumps(_apx_doc(extra={"max_work": 100})), encoding="utf-8")
        ds = self.tmp / "ds"
        cp = _cli(["json-to-graph", "--input", str(sp), "--output-dir", str(ds), "--mode", "dataset", "--query-id", "q1"])
        self.assertEqual(cp.returncode, 0, msg=cp.stderr)
        rdir = Path(json.loads(cp.stdout)["run_directory"])

        # Corrupt file_sha256.codec_json with 64 zeros
        man_p = rdir / "manifest.json"
        man = json.loads(man_p.read_text(encoding="utf-8"))
        orig_text = man_p.read_text(encoding="utf-8")
        man["file_sha256"]["codec_json"] = "0" * 64
        man_p.write_text(json.dumps(man), encoding="utf-8")
        vp = _vci(["--source", str(sp), "--bundle-dir", str(rdir)])
        self.assertNotEqual(vp.returncode, 0, msg=f"RF40-F05 REPRODUCED: corrupted codec_json digest passed: {vp.stdout}")

        # Unknown manifest_schema
        man_p.write_text(orig_text, encoding="utf-8")
        man2 = json.loads(orig_text)
        man2["manifest_schema"] = "unknown"
        man_p.write_text(json.dumps(man2), encoding="utf-8")
        vp2 = _vci(["--source", str(sp), "--bundle-dir", str(rdir)])
        self.assertNotEqual(vp2.returncode, 0, msg="RF40-F05 REPRODUCED: unknown manifest_schema passed")

    def test_f06_resource_admission_across_all_modes_and_bounds(self):
        """RF40-F06: max_edges dynamic peak in register-dataset, limits in graph-to-json, non-positive limits."""
        dg = self.tmp / "data.graph"
        dg.write_text("v 0 1\nv 1 1\nv 2 1\ne 0 1 1\n", encoding="ascii")
        sg = self.tmp / "stream.update"
        sg.write_text("e 1 2 1\n", encoding="ascii")
        cp = _cli([
            "register-dataset", "--data-graph", str(dg), "--stream", str(sg),
            "--output-dir", str(self.tmp / "reg_lim"), "--max-edges", "1",
        ])
        self.assertNotEqual(cp.returncode, 0, msg=f"RF40-F06 REPRODUCED: peak_data_edges=2 passed --max-edges 1: {cp.stdout}")

        # Test graph-to-json respects --max-edges and rejects --max-edges 0
        sp = self.tmp / "src.json"
        sp.write_text(json.dumps(_apx_doc(edges=4)), encoding="utf-8")
        out_f = self.tmp / "out_f"
        self.assertEqual(_cli(["json-to-graph", "--input", str(sp), "--output-dir", str(out_f)]).returncode, 0)
        bdir = next(out_f.iterdir())
        cp_rev_lim = _cli(["graph-to-json", "--input-dir", str(bdir), "--output", str(self.tmp / "rlim.json"), "--max-edges", "2"])
        self.assertNotEqual(cp_rev_lim.returncode, 0, msg="RF40-F06 REPRODUCED: graph-to-json ignored --max-edges")

        cp_zero = _cli(["json-to-graph", "--input", str(sp), "--output-dir", str(self.tmp / "z"), "--max-edges", "0"])
        self.assertNotEqual(cp_zero.returncode, 0, msg="RF40-F06 REPRODUCED: --max-edges 0 accepted")

        # Bounded chunked line reader: single 300 KB unbroken line without '\n' triggers limit mid-read
        from converter_io import ConversionError as IOErr, ResourceLimits as RL, iter_bounded_lines
        giant_file = self.tmp / "unbroken.jsonl"
        giant_file.write_bytes(b"{" + b"a" * 300_000)
        with giant_file.open("rb") as fb:
            with self.assertRaises(IOErr):
                for _ in iter_bounded_lines(fb, max_line_bytes=65536, max_total_bytes=1_000_000):
                    pass

        # Manifest / metadata size cap enforced before read_bytes on graph-to-json
        cp_meta_lim = _cli(["graph-to-json", "--input-dir", str(bdir), "--output", str(self.tmp / "mlim.json"), "--max-metadata-bytes", "32"])
        self.assertNotEqual(cp_meta_lim.returncode, 0)

    def test_f07_incomplete_managed_bundle_refuses_silent_fallback(self):
        """RF40-F07: deleting metadata.json from managed bundle must fail graph-to-json --k without fallback."""
        sp = self.tmp / "src.json"
        sp.write_text(json.dumps(_apx_doc()), encoding="utf-8")
        out_f = self.tmp / "out_f"
        self.assertEqual(_cli(["json-to-graph", "--input", str(sp), "--output-dir", str(out_f)]).returncode, 0)
        bdir = next(out_f.iterdir())
        self.assertTrue((bdir / ".rf40-managed").exists())
        (bdir / "metadata.json").unlink()
        cp = _cli(["graph-to-json", "--input-dir", str(bdir), "--output", str(self.tmp / "inc.json"), "--k", "1"])
        self.assertNotEqual(cp.returncode, 0, msg=f"RF40-F07 REPRODUCED: incomplete managed bundle fell back silently: {cp.stdout}")
        # Explicit recovery flag allows intentional format conversion
        cp_exp = _cli([
            "graph-to-json", "--input-dir", str(bdir), "--output", str(self.tmp / "inc_ok.json"),
            "--k", "1", "--allow-incomplete-managed-fallback",
        ])
        self.assertEqual(cp_exp.returncode, 0, msg=cp_exp.stderr)
        self.assertEqual(json.loads(cp_exp.stdout)["mode"], "format_conversion")

    def test_f08_dataset_reuse_minimal_run_manifest_and_zero_temp_rewrite(self):
        """RF40-F08: dataset run manifest does NOT duplicate initial_graph/updates layout on every run."""
        sp = self.tmp / "src_500.json"
        sp.write_text(json.dumps(_apx_doc(edges=50)), encoding="utf-8")
        ds = self.tmp / "ds_reuse"
        cp1 = _cli(["json-to-graph", "--input", str(sp), "--output-dir", str(ds), "--mode", "dataset", "--query-id", "q1"])
        self.assertEqual(cp1.returncode, 0, msg=cp1.stderr)
        sp2 = self.tmp / "src_500_k0.json"
        sp2.write_text(json.dumps(_apx_doc(k=0, edges=50)), encoding="utf-8")
        cp2 = _cli(["json-to-graph", "--input", str(sp2), "--output-dir", str(ds), "--mode", "dataset", "--query-id", "q1_k0"])
        self.assertEqual(cp2.returncode, 0, msg=cp2.stderr)
        out2 = json.loads(cp2.stdout)
        self.assertEqual(out2["artifact_reuse_status"]["data_graph"], "reused_verified")
        self.assertEqual(out2["artifact_reuse_status"]["stream_update"], "reused_verified")
        r2_dir = Path(out2["run_directory"])
        man2 = json.loads((r2_dir / "manifest.json").read_text(encoding="utf-8"))
        # Runtime manifest must NOT inline huge initial_graph / updates archival arrays!
        self.assertNotIn("initial_graph", man2.get("layout", {}), msg="RF40-F08: per-run manifest still embeds full initial_graph layout")
        # Round-trip via externalized dataset_layout must still restore LOGICAL_HASH_MATCH!
        cp_rev = _cli(["graph-to-json", "--input-dir", str(r2_dir), "--output", str(self.tmp / "rev_r2.json")])
        self.assertEqual(cp_rev.returncode, 0, msg=cp_rev.stderr)
        self.assertEqual(json.loads(cp_rev.stdout)["source_hash_verification_status"], "LOGICAL_HASH_MATCH")
        # Verifier checks both manifest and externalized dataset_layout hashes!
        self.assertEqual(_vci(["--source", str(sp2), "--bundle-dir", str(r2_dir)]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
