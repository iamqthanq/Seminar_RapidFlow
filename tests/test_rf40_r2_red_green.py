"""
RF40-R2 RED-BEFORE-GREEN & Cross-Component Invariant Tests (R1-F01 .. R1-F07 + Section 11).

Supports `RF40_TEST_TARGET_ROOT` env var so the exact same suite runs cleanly
against extracted reviewed revision 7d75af1 (proving RED) before running
against the remediated R2 workspace (proving GREEN).
"""
from __future__ import annotations

import json
import multiprocessing
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TARGET_ROOT = Path(os.environ.get("RF40_TEST_TARGET_ROOT", str(Path(__file__).resolve().parent.parent)))
SCRIPTS_DIR = TARGET_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import convert_graph_format as cgf  # noqa: E402
from converter_codec import ConversionError, DatasetCodec, sha256_hex  # noqa: E402
import converter_dataset as cd  # noqa: E402
import verify_converter_independent as vci  # noqa: E402


def _cli(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "convert_graph_format.py"), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _vci_cli(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "verify_converter_independent.py"), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _apx_doc(
    *,
    case_id: str = "r2_case",
    k: int = 1,
    g_verts=None,
    g_edges=None,
    q_verts=None,
    q_edges=None,
    updates=None,
    extra=None,
):
    doc = {
        "case_id": case_id,
        "k": k,
        "query": {
            "vertices": q_verts if q_verts is not None else [{"id": i, "label": 1} for i in range(4)],
            "edges": q_edges if q_edges is not None else [
                {"u": 0, "v": 1, "label": 20}, {"u": 1, "v": 2, "label": 20},
                {"u": 2, "v": 3, "label": 20}, {"u": 3, "v": 0, "label": 20},
                {"u": 0, "v": 2, "label": 20},
            ],
        },
        "initial_graph": {
            "vertices": g_verts if g_verts is not None else [{"id": i, "label": 1} for i in range(4)],
            "edges": g_edges if g_edges is not None else [
                {"u": 0, "v": 1, "label": 20}, {"u": 1, "v": 2, "label": 20},
                {"u": 2, "v": 3, "label": 20}, {"u": 3, "v": 0, "label": 20},
            ],
        },
        "updates": updates if updates is not None else [{"op": "+", "u": 0, "v": 2, "label": 20}],
    }
    if extra:
        doc.update(extra)
    return doc


def _concurrent_reg_worker(
    target_scripts: str,
    barrier,
    dg_str: str,
    qg_str: str,
    sg_str: str,
    out_str: str,
    ds_id: str,
    q_res,
):
    sys.path.insert(0, target_scripts)
    import convert_graph_format as worker_cgf
    import converter_dataset as worker_cd

    orig_write = worker_cd.write_bytes_hashed
    entered_once = [False]

    def hooked_write(dest, content):
        if dest.name.endswith("manifest.json") and not entered_once[0]:
            entered_once[0] = True
            barrier.wait(timeout=10)
        return orig_write(dest, content)

    worker_cd.write_bytes_hashed = hooked_write
    try:
        res = worker_cd.register_existing_graph_dataset(
            Path(dg_str), Path(sg_str), Path(qg_str), 0, Path(out_str),
            dataset_id=ds_id, edge_connectivity_fn=worker_cgf.edge_connectivity_pairs,
        )
        q_res.put(("OK", ds_id, res["sha256"]))
    except Exception as exc:
        q_res.put(("ERR", ds_id, str(exc)))


def _concurrent_layout_worker(target_scripts: str, barrier, layout_path: str, payload: bytes, q_res):
    sys.path.insert(0, target_scripts)
    import converter_dataset as worker_cd

    orig_write = worker_cd.write_bytes_hashed
    synced = [False]

    def hooked_write(dest, content):
        if not synced[0]:
            synced[0] = True
            barrier.wait(timeout=10)
        return orig_write(dest, content)

    worker_cd.write_bytes_hashed = hooked_write
    try:
        res = worker_cd._write_shared_bytes_or_verify_identical(Path(layout_path), payload)
        q_res.put(("OK", res))
    except Exception as exc:
        q_res.put(("ERR", str(exc)))


class TestRF40R2Findings(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rf40_r2_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_r2_f01_dataset_writer_resource_limits(self):
        """R1-F01: --max-metadata-bytes applies to codec, layout, manifest, and --extend-codec."""
        sp = self.tmp / "w.json"
        sp.write_text(json.dumps(_apx_doc()), encoding="utf-8")
        ds = self.tmp / "ds_lim"

        # 1) --max-metadata-bytes 1 must FAIL cleanly without publishing run manifest or codec
        cp = _cli(["json-to-graph", "--input", str(sp), "--output-dir", str(ds), "--mode", "dataset", "--max-metadata-bytes", "1"])
        self.assertNotEqual(cp.returncode, 0, msg=f"R1-F01 REPRODUCED: exited 0 with --max-metadata-bytes 1: {cp.stdout}")
        self.assertFalse((ds / "codec.json").exists())
        if (ds / "runs").exists():
            self.assertEqual(list((ds / "runs").iterdir()), [])

        # 2) Valid run succeeds
        cp_ok = _cli(["json-to-graph", "--input", str(sp), "--output-dir", str(ds), "--mode", "dataset", "--query-id", "q1"])
        self.assertEqual(cp_ok.returncode, 0, msg=cp_ok.stderr)
        r1 = Path(json.loads(cp_ok.stdout)["run_directory"])
        man_size = (r1 / "manifest.json").stat().st_size

        # 3) Exact boundary (man_size - 1) on new run fails WITHOUT corrupting run1 or codec
        sp2 = self.tmp / "w2.json"
        sp2.write_text(json.dumps(_apx_doc(case_id="c2", k=0)), encoding="utf-8")
        cp_bnd = _cli([
            "json-to-graph", "--input", str(sp2), "--output-dir", str(ds), "--mode", "dataset",
            "--query-id", "q2", "--max-metadata-bytes", str(man_size - 1),
        ])
        self.assertNotEqual(cp_bnd.returncode, 0)
        self.assertEqual(len(list((ds / "runs").iterdir())), 1)
        self.assertEqual(_cli(["graph-to-json", "--input-dir", str(r1), "--output", str(self.tmp / "r1_check.json")]).returncode, 0)

    def test_r2_f02_dataset_identity_and_vertex_universe_consistency(self):
        """R1-F02: mismatched dataset_id or mismatched vertex IDs (even equal count) rejected cleanly."""
        sp1 = self.tmp / "w1.json"
        sp1.write_text(json.dumps(_apx_doc(case_id="c1")), encoding="utf-8")
        ds = self.tmp / "ds_id"
        cp1 = _cli(["json-to-graph", "--input", str(sp1), "--output-dir", str(ds), "--mode", "dataset", "--dataset-id", "A", "--query-id", "q1"])
        self.assertEqual(cp1.returncode, 0, msg=cp1.stderr)
        r1 = Path(json.loads(cp1.stdout)["run_directory"])

        # 1) Same dir + same G/S + dataset_id=B MUST fail on writer (never produce manifest rejected by reader!)
        cp2 = _cli(["json-to-graph", "--input", str(sp1), "--output-dir", str(ds), "--mode", "dataset", "--dataset-id", "B", "--query-id", "q2"])
        self.assertNotEqual(cp2.returncode, 0, msg=f"R1-F02 REPRODUCED: writer accepted dataset_id=B against codec A: {cp2.stdout}")

        # 2) Equal vertex count (4), different vertex IDs {0, 1, 2, 99} against identity {0,1,2,3} MUST fail!
        sp_diff_ids = self.tmp / "w_diff.json"
        sp_diff_ids.write_text(json.dumps(_apx_doc(
            case_id="diff_ids",
            g_verts=[{"id": 0, "label": 1}, {"id": 1, "label": 1}, {"id": 2, "label": 1}, {"id": 99, "label": 1}],
            g_edges=[{"u": 0, "v": 1, "label": 20}, {"u": 1, "v": 2, "label": 20}, {"u": 2, "v": 99, "label": 20}],
            updates=[{"op": "+", "u": 0, "v": 99, "label": 20}],
        )), encoding="utf-8")
        cp_diff = _cli(["json-to-graph", "--input", str(sp_diff_ids), "--output-dir", str(ds), "--mode", "dataset", "--dataset-id", "A", "--query-id", "q_bad_ids"])
        self.assertNotEqual(cp_diff.returncode, 0, msg="R1-F02: equal vertex count with out-of-universe ID 99 accepted silently")

        # 3) Positive: omitting --dataset-id on --codec <external_A> aligns cleanly and reads back!
        ds_ext = self.tmp / "ds_ext_codec"
        cp_ext = _cli([
            "json-to-graph", "--input", str(sp1), "--output-dir", str(ds_ext), "--mode", "dataset",
            "--codec", str(ds / "codec.json"), "--query-id", "q_ext",
        ])
        self.assertEqual(cp_ext.returncode, 0, msg=cp_ext.stderr)
        r_ext = Path(json.loads(cp_ext.stdout)["run_directory"])
        self.assertEqual(_cli(["graph-to-json", "--input-dir", str(r_ext), "--output", str(self.tmp / "rev_ext.json")]).returncode, 0)

        # 4) Supplying raw_identity_sparse codec to dense json-to-graph explicitly rejected before write
        dg_sp = self.tmp / "raw_sp.graph"
        dg_sp.write_text("v 10 1\nv 20 1\ne 10 20 2\n", encoding="ascii")
        reg_sp = self.tmp / "reg_sp"
        self.assertEqual(_cli(["register-dataset", "--data-graph", str(dg_sp), "--output-dir", str(reg_sp), "--dataset-id", "sp_raw"]).returncode, 0)
        cp_bad_use = _cli([
            "json-to-graph", "--input", str(sp1), "--output-dir", str(self.tmp / "ds_from_raw"),
            "--mode", "dataset", "--codec", str(reg_sp / "codec.json"),
        ])
        self.assertNotEqual(cp_bad_use.returncode, 0)

        # Existing run1 still clean
        self.assertEqual(_cli(["graph-to-json", "--input-dir", str(r1), "--output", str(self.tmp / "r1_still_ok.json")]).returncode, 0)

    def test_r2_f03_numeric_preserved_mixed_extend_codec(self):
        """R1-F03: --preserve-numeric-codes --extend-codec with new string label produces readable v2 codec."""
        sp1 = self.tmp / "w_num.json"
        sp1.write_text(json.dumps(_apx_doc(case_id="num1")), encoding="utf-8")
        ds = self.tmp / "ds_np"
        cp1 = _cli([
            "json-to-graph", "--input", str(sp1), "--output-dir", str(ds),
            "--mode", "dataset", "--preserve-numeric-codes", "--query-id", "q_base",
        ])
        self.assertEqual(cp1.returncode, 0, msg=cp1.stderr)
        r1 = Path(json.loads(cp1.stdout)["run_directory"])
        c1 = json.loads((ds / "codec.json").read_text(encoding="utf-8"))
        self.assertTrue(c1["numeric_preserved"])
        self.assertIn([20, "int", 20], c1["edge_label_mapping"]["entries"])

        # Add query with new string label "new" via --preserve-numeric-codes --extend-codec
        sp2 = self.tmp / "w_ext_str.json"
        sp2.write_text(json.dumps(_apx_doc(
            case_id="ext_str",
            q_edges=[
                {"u": 0, "v": 1, "label": "new"}, {"u": 1, "v": 2, "label": 20},
                {"u": 2, "v": 3, "label": 20}, {"u": 3, "v": 0, "label": 20},
                {"u": 0, "v": 2, "label": 20},
            ],
        )), encoding="utf-8")
        cp2 = _cli([
            "json-to-graph", "--input", str(sp2), "--output-dir", str(ds),
            "--mode", "dataset", "--preserve-numeric-codes", "--extend-codec", "--query-id", "q_str",
        ])
        self.assertEqual(cp2.returncode, 0, msg=cp2.stderr)
        r2 = Path(json.loads(cp2.stdout)["run_directory"])

        # MUST preserve earlier code 20 -> 20 AND remain readable by same-version reader & independent verifier!
        c2_doc = json.loads((ds / "codec_v2.json").read_text(encoding="utf-8"))
        self.assertIn([20, "int", 20], c2_doc["edge_label_mapping"]["entries"])
        self.assertIn([21, "str", "new"], c2_doc["edge_label_mapping"]["entries"])

        cp_rev2 = _cli(["graph-to-json", "--input-dir", str(r2), "--output", str(self.tmp / "rev_r2.json")])
        self.assertEqual(cp_rev2.returncode, 0, msg=f"R1-F03 REPRODUCED: reader failed on extended codec: {cp_rev2.stderr}")
        self.assertEqual(json.loads(cp_rev2.stdout)["source_hash_verification_status"], "LOGICAL_HASH_MATCH")

        # Old run r1 and new run r2 both verify cleanly!
        self.assertEqual(_cli(["graph-to-json", "--input-dir", str(r1), "--output", str(self.tmp / "rev_r1.json")]).returncode, 0)
        self.assertEqual(_vci_cli(["--source", str(sp2), "--bundle-dir", str(r2), "--m0-parity"]).returncode, 0)

    def test_r2_f04_registered_dataset_semantic_codec_coverage(self):
        """R1-F04: removing/corrupting codec mappings on registered dataset (with updated SHA-256) must FAIL."""
        dg = self.tmp / "data.graph"
        qg = self.tmp / "query.graph"
        sg = self.tmp / "stream.update"
        dg.write_text("v 0 10\nv 1 10\nv 2 10\ne 0 1 20\n", encoding="ascii")
        qg.write_text("v 0 10\nv 1 10\ne 0 1 20\n", encoding="ascii")
        sg.write_text("e 1 2 20\n", encoding="ascii")

        reg = self.tmp / "reg"
        self.assertEqual(_cli([
            "register-dataset", "--data-graph", str(dg), "--query-graph", str(qg), "--stream", str(sg),
            "--k", "0", "--output-dir", str(reg), "--dataset-id", "rf40_sem",
        ]).returncode, 0)

        def _rehash_codec_and_manifest(target_dir: Path, mut_fn):
            cod = json.loads((target_dir / "codec.json").read_text(encoding="utf-8"))
            man = json.loads((target_dir / "manifest.json").read_text(encoding="utf-8"))
            mut_fn(cod, man)
            cb = (json.dumps(cod, sort_keys=True, indent=2) + "\n").encode("utf-8")
            (target_dir / "codec.json").write_bytes(cb)
            c_disk_sha = sha256_hex(cb)
            man["file_sha256"]["codec_json"] = c_disk_sha
            man["codec_sha256"] = c_disk_sha
            # Compute logical sha256 cleanly
            c_log = json.dumps(cod, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            man["codec_logical_sha256"] = sha256_hex(c_log)
            (target_dir / "manifest.json").write_text(json.dumps(man, indent=2), encoding="utf-8")

        # 1) Remove edge_label_mapping entries from codec.json
        d1 = self.tmp / "mut1"
        shutil.copytree(reg, d1)
        _rehash_codec_and_manifest(d1, lambda c, m: c["edge_label_mapping"].__setitem__("entries", []))
        cp1 = _cli(["graph-to-json", "--input-dir", str(d1), "--output", str(self.tmp / "o1.json")])
        self.assertNotEqual(cp1.returncode, 0, msg=f"R1-F04 REPRODUCED: missing edge labels accepted: {cp1.stdout}")

        # 2) Move data edge label 20 into query_label_extensions while omitting from base codec
        d2 = self.tmp / "mut2"
        shutil.copytree(reg, d2)
        def _sneak_in_qext(c, m):
            c["edge_label_mapping"]["entries"] = []
            m["query_label_extensions"] = {"vertex": None, "edge": {"kind": "compact_table", "entries": [[20, "int", 20]]}}
        _rehash_codec_and_manifest(d2, _sneak_in_qext)
        cp2 = _cli(["graph-to-json", "--input-dir", str(d2), "--output", str(self.tmp / "o2.json")])
        self.assertNotEqual(cp2.returncode, 0)

        # 3) Mismatch counts.peak_data_edges
        d3 = self.tmp / "mut3"
        shutil.copytree(reg, d3)
        _rehash_codec_and_manifest(d3, lambda c, m: m["counts"].__setitem__("peak_data_edges", 999))
        self.assertNotEqual(_cli(["graph-to-json", "--input-dir", str(d3), "--output", str(self.tmp / "o3.json")]).returncode, 0)

    def test_r2_f05_bidirectional_execution_config_parity(self):
        """R1-F05: adding max_work=1 to manifest when absent in source must FAIL independent verifier."""
        sp = self.tmp / "src.json"
        sp.write_text(json.dumps(_apx_doc()), encoding="utf-8")  # No max_work!
        ds = self.tmp / "ds_exec"
        cp = _cli(["json-to-graph", "--input", str(sp), "--output-dir", str(ds), "--mode", "dataset", "--query-id", "q1"])
        self.assertEqual(cp.returncode, 0, msg=cp.stderr)
        rdir = Path(json.loads(cp.stdout)["run_directory"])

        # Positive check first
        self.assertEqual(_vci_cli(["--source", str(sp), "--bundle-dir", str(rdir)]).returncode, 0)

        # Inject unexpected "max_work": 1 into manifest.source_extra_fields
        man_p = rdir / "manifest.json"
        man = json.loads(man_p.read_text(encoding="utf-8"))
        man["source_extra_fields"]["max_work"] = 1
        man_p.write_text(json.dumps(man, indent=2), encoding="utf-8")
        vp = _vci_cli(["--source", str(sp), "--bundle-dir", str(rdir)])
        self.assertNotEqual(vp.returncode, 0, msg=f"R1-F05 REPRODUCED: injected max_work=1 passed verifier: {vp.stdout}")

        # Same check on lossless metadata.json!
        out_l = self.tmp / "lossless"
        self.assertEqual(_cli(["json-to-graph", "--input", str(sp), "--output-dir", str(out_l)]).returncode, 0)
        bdir = next(out_l.iterdir())
        meta_p = bdir / "metadata.json"
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        meta["source_extra_fields"]["continue_on_error"] = True
        meta_p.write_text(json.dumps(meta), encoding="utf-8")
        vp_l = _vci_cli(["--source", str(sp), "--bundle-dir", str(bdir)])
        self.assertNotEqual(vp_l.returncode, 0)

    def test_r2_f06_concurrent_registration_and_shared_layout_locks(self):
        """R1-F06: two processes racing on register-dataset -> strictly 1 succeeds, loser leaves winner intact."""
        dg_a = self.tmp / "ga.graph"; dg_a.write_text("v 0 1\nv 1 1\ne 0 1 1\n", encoding="ascii")
        qg_a = self.tmp / "qa.graph"; qg_a.write_text("v 0 1\nv 1 1\ne 0 1 1\n", encoding="ascii")
        sg_a = self.tmp / "sa.update"; sg_a.write_text("", encoding="ascii")

        dg_b = self.tmp / "gb.graph"; dg_b.write_text("v 0 2\nv 1 2\ne 0 1 2\n", encoding="ascii")
        qg_b = self.tmp / "qb.graph"; qg_b.write_text("v 0 2\nv 1 2\ne 0 1 2\n", encoding="ascii")
        sg_b = self.tmp / "sb.update"; sg_b.write_text("", encoding="ascii")

        out_race = self.tmp / "race_reg"
        ctx = multiprocessing.get_context("spawn")
        barrier = ctx.Barrier(2)
        q_res = ctx.Queue()

        p1 = ctx.Process(target=_concurrent_reg_worker, args=(str(SCRIPTS_DIR), barrier, str(dg_a), str(qg_a), str(sg_a), str(out_race), "ds_A", q_res))
        p2 = ctx.Process(target=_concurrent_reg_worker, args=(str(SCRIPTS_DIR), barrier, str(dg_b), str(qg_b), str(sg_b), str(out_race), "ds_B", q_res))
        p1.start(); p2.start()
        p1.join(timeout=15); p2.join(timeout=15)

        results = [q_res.get_nowait(), q_res.get_nowait()]
        oks = [r for r in results if r[0] == "OK"]
        errs = [r for r in results if r[0] == "ERR"]
        self.assertEqual(len(oks), 1, msg=f"R1-F06 REPRODUCED: concurrent race yielded {len(oks)} winners: {results}")
        self.assertEqual(len(errs), 1)

        # Winner's committed manifest + codec must be completely consistent and valid!
        winner_id = oks[0][1]
        man = json.loads((out_race / "manifest.json").read_text(encoding="utf-8"))
        cod = json.loads((out_race / "codec.json").read_text(encoding="utf-8"))
        self.assertEqual(man["dataset_id"], winner_id)
        self.assertEqual(cod["dataset_id"], winner_id)
        self.assertEqual(_cli(["graph-to-json", "--input-dir", str(out_race), "--output", str(self.tmp / "race_win.json")]).returncode, 0)

        # Also test concurrent conflicting _write_shared_bytes_or_verify_identical
        sh_path = self.tmp / "shared_layout.json"
        b2 = ctx.Barrier(2)
        q2 = ctx.Queue()
        pl1 = ctx.Process(target=_concurrent_layout_worker, args=(str(SCRIPTS_DIR), b2, str(sh_path), b'{"v":1}\n', q2))
        pl2 = ctx.Process(target=_concurrent_layout_worker, args=(str(SCRIPTS_DIR), b2, str(sh_path), b'{"v":2}\n', q2))
        pl1.start(); pl2.start()
        pl1.join(timeout=15); pl2.join(timeout=15)
        res2 = [q2.get_nowait(), q2.get_nowait()]
        self.assertEqual(sum(1 for r in res2 if r[0] == "OK"), 1)
        self.assertEqual(sum(1 for r in res2 if r[0] == "ERR"), 1)

    def test_r2_f07_archival_layout_identity_separation(self):
        """R1-F07: identical G/S with reversed vertex order or reversed static edge u>v share G/S cleanly."""
        g1_v = [{"id": 0, "label": 1}, {"id": 1, "label": 1}, {"id": 2, "label": 1}, {"id": 3, "label": 1}]
        g2_v = list(reversed(g1_v))  # Different array order, IDENTICAL semantics & encoded data.graph!
        g1_e = [{"u": 0, "v": 1, "label": 20}, {"u": 1, "v": 2, "label": 20}, {"u": 2, "v": 3, "label": 20}, {"u": 3, "v": 0, "label": 20}]
        g2_e = [{"u": 1, "v": 0, "label": 20}, {"u": 2, "v": 1, "label": 20}, {"u": 3, "v": 2, "label": 20}, {"u": 0, "v": 3, "label": 20}]

        sp1 = self.tmp / "l1.json"
        sp1.write_text(json.dumps(_apx_doc(case_id="lay1", g_verts=g1_v, g_edges=g1_e)), encoding="utf-8")
        sp2 = self.tmp / "l2.json"
        sp2.write_text(json.dumps(_apx_doc(case_id="lay2", k=0, g_verts=g2_v, g_edges=g2_e, extra={"note": "layout2"})), encoding="utf-8")

        ds = self.tmp / "ds_layout_sep"
        cp1 = _cli(["json-to-graph", "--input", str(sp1), "--output-dir", str(ds), "--mode", "dataset", "--query-id", "q1"])
        self.assertEqual(cp1.returncode, 0, msg=cp1.stderr)
        cp2 = _cli(["json-to-graph", "--input", str(sp2), "--output-dir", str(ds), "--mode", "dataset", "--query-id", "q2"])
        self.assertEqual(cp2.returncode, 0, msg=f"R1-F07 REPRODUCED: reordered G/S failed dataset reuse: {cp2.stderr}")

        out1 = json.loads(cp1.stdout)
        out2 = json.loads(cp2.stdout)
        self.assertEqual(out2["artifact_reuse_status"]["data_graph"], "reused_verified")
        self.assertEqual(out2["artifact_reuse_status"]["stream_update"], "reused_verified")

        # Both round-trip faithfully to their respective original vertex/edge orientation & extra fields!
        r1 = Path(out1["run_directory"]); r2 = Path(out2["run_directory"])
        self.assertEqual(_cli(["graph-to-json", "--input-dir", str(r1), "--output", str(self.tmp / "o1.json")]).returncode, 0)
        self.assertEqual(_cli(["graph-to-json", "--input-dir", str(r2), "--output", str(self.tmp / "o2.json")]).returncode, 0)
        rev2 = json.loads((self.tmp / "o2.json").read_text(encoding="utf-8"))
        self.assertEqual([v["id"] for v in rev2["initial_graph"]["vertices"]], [3, 2, 1, 0])
        self.assertEqual(rev2["initial_graph"]["edges"][0]["u"], 1)
        self.assertEqual(rev2["note"], "layout2")


if __name__ == "__main__":
    unittest.main()
