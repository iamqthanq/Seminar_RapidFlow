#!/usr/bin/env python3
"""
RF40-R2 Cross-Component Consistency & Adversarial Matrix Tests.
Complements tests/test_rf40_r2_red_green.py (which stays strictly untouched as the 7-test RED/GREEN baseline).
"""
from __future__ import annotations

import hashlib
import json
import multiprocessing
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from converter_codec import ConversionError, DatasetCodec  # noqa: E402
from convert_graph_format import read_rapidflow  # noqa: E402
from converter_dataset import register_existing_graph_dataset  # noqa: E402


def _run_cli(*args: str, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "convert_graph_format.py"), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _run_verifier(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "verify_converter_independent.py"), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def _concurrent_dataset_worker(
    src_path: str, ds_dir: str, query_id: str, codec_path: str, barrier: multiprocessing.Barrier, out_q: multiprocessing.Queue
) -> None:
    try:
        barrier.wait(timeout=15)
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS_DIR / "convert_graph_format.py"),
                "json-to-graph",
                "--input",
                src_path,
                "--mode",
                "dataset",
                "--dataset-id",
                "shared_ds",
                "--query-id",
                query_id,
                "--output-dir",
                ds_dir,
                "--codec",
                codec_path,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        out_q.put((query_id, proc.returncode, proc.stdout, proc.stderr))
    except Exception as exc:
        out_q.put((query_id, -1, "", str(exc)))


class TestRF40R2CrossComponentMatrix(unittest.TestCase):
    def _sample_apx(self, *, case_id: str = "r2_mat", extra_exec: dict | None = None) -> dict:
        doc = {
            "case_id": case_id,
            "k": 0,
            "query": {
                "vertices": [{"id": 0, "label": "qA"}, {"id": 1, "label": 1}],
                "edges": [{"u": 0, "v": 1, "label": "qe"}],
            },
            "initial_graph": {
                "vertices": [
                    {"id": 100, "label": "gA"},
                    {"id": 200, "label": 1},
                    {"id": 300, "label": "gB"},
                ],
                "edges": [{"u": 100, "v": 200, "label": 7}],
            },
            "updates": [{"op": "+", "u": 200, "v": 300, "label": "se"}],
        }
        if extra_exec:
            doc.update(extra_exec)
        return doc

    def test_m01_raw_identity_sparse_rejected_in_lossless_and_dataset_codec_reuse(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            raw_d = tmp / "sparse_data.graph"
            raw_d.write_text("v 10 0\nv 20 1\nv 30 0\ne 10 20 7\ne 20 30 7\n", encoding="utf-8")
            raw_s = tmp / "sparse.update"
            raw_s.write_text("e 10 30 7\n", encoding="utf-8")
            reg_dir = tmp / "reg"
            register_existing_graph_dataset(raw_d, raw_s, None, None, reg_dir, dataset_id="sp_ds")

            src_json = tmp / "w.json"
            src_json.write_text(
                json.dumps(
                    {
                        "case_id": "sp_run",
                        "k": 0,
                        "query": {"vertices": [{"id": 0, "label": 0}, {"id": 1, "label": 1}], "edges": [{"u": 0, "v": 1, "label": 7}]},
                        "initial_graph": {"vertices": [{"id": 10, "label": 0}, {"id": 20, "label": 1}, {"id": 30, "label": 0}], "edges": [{"u": 10, "v": 20, "label": 7}]},
                        "updates": [{"op": "+", "u": 10, "v": 30, "label": 7}],
                    }
                ),
                encoding="utf-8",
            )
            p_loss = _run_cli(
                "json-to-graph", "--input", str(src_json), "--mode", "lossless",
                "--codec", str(reg_dir / "codec.json"), "--output-dir", str(tmp / "out_loss"),
            )
            self.assertNotEqual(p_loss.returncode, 0)
            self.assertIn("raw_identity_sparse", p_loss.stderr)

            p_ds = _run_cli(
                "json-to-graph", "--input", str(src_json), "--mode", "dataset", "--dataset-id", "sp_ds",
                "--output-dir", str(tmp / "ds_dir"), "--codec", str(reg_dir / "codec.json"),
            )
            self.assertNotEqual(p_ds.returncode, 0)
            self.assertIn("raw_identity_sparse", p_ds.stderr)

    def test_m02_query_extension_data_smuggling_rejected_by_reader_and_verifier(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            src_json = tmp / "w.json"
            src_json.write_text(json.dumps(self._sample_apx()), encoding="utf-8")
            ds_dir = tmp / "ds"
            proc = _run_cli(
                "json-to-graph", "--input", str(src_json), "--mode", "dataset",
                "--dataset-id", "smuggle_ds", "--query-id", "q0", "--output-dir", str(ds_dir),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res = json.loads(proc.stdout)
            run_dir = Path(res["run_directory"])

            codec_p = ds_dir / "codec.json"
            man_p = run_dir / "manifest.json"
            codec = json.loads(codec_p.read_text(encoding="utf-8"))
            man = json.loads(man_p.read_text(encoding="utf-8"))
            v_tbl = codec["vertex_label_mapping"]["entries"]
            moved = [row for row in v_tbl if row[0] == 1]
            self.assertTrue(moved)
            codec["vertex_label_mapping"]["entries"] = [row for row in v_tbl if row[0] != 1]
            cbytes = (json.dumps(codec, sort_keys=True) + "\n").encode("utf-8")
            codec_p.write_bytes(cbytes)
            csha = hashlib.sha256(cbytes).hexdigest()
            man["codec_sha256"] = csha
            man["file_sha256"]["codec_json"] = csha
            man["codec_logical_sha256"] = DatasetCodec.from_json_file(codec_p).compute_sha256()
            qext = man.setdefault("query_label_extensions", {})
            qext["vertex"] = {"kind": "compact_table", "entries": moved}
            man_p.write_text(json.dumps(man, sort_keys=True, indent=2) + "\n", encoding="utf-8")

            with self.assertRaises(ConversionError):
                read_rapidflow(run_dir)
            vproc = _run_verifier("--source", str(src_json), "--bundle-dir", str(run_dir), "--codec", str(codec_p))
            self.assertNotEqual(vproc.returncode, 0)

    def test_m03_registered_dataset_tampered_counts_or_file_bytes_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            raw_d = tmp / "data.graph"
            raw_q = tmp / "query.graph"
            raw_s = tmp / "stream.update"
            raw_d.write_text("v 0 0\nv 1 1\nv 2 0\ne 0 1 7\ne 1 2 7\n", encoding="utf-8")
            raw_q.write_text("v 0 0\nv 1 1\ne 0 1 7\n", encoding="utf-8")
            raw_s.write_text("e 0 2 7\n", encoding="utf-8")
            reg_dir = tmp / "reg"
            register_existing_graph_dataset(raw_d, raw_s, raw_q, 0, reg_dir, dataset_id="reg_cnt")

            man_p = reg_dir / "manifest.json"
            orig_man = json.loads(man_p.read_text(encoding="utf-8"))

            bad_counts = json.loads(json.dumps(orig_man))
            bad_counts["counts"]["stream_updates"] = 999
            man_p.write_text(json.dumps(bad_counts, indent=2), encoding="utf-8")
            with self.assertRaises(ConversionError):
                read_rapidflow(reg_dir)

            bad_bytes = json.loads(json.dumps(orig_man))
            bad_bytes["file_bytes"]["data_graph"] += 123
            man_p.write_text(json.dumps(bad_bytes, indent=2), encoding="utf-8")
            with self.assertRaises(ConversionError):
                read_rapidflow(reg_dir)

    def test_m04_bidirectional_exec_config_and_case_id_in_both_modes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            src_with = tmp / "with_cfg.json"
            src_with.write_text(
                json.dumps(self._sample_apx(case_id="cfg_case", extra_exec={"max_work": 500, "continue_on_error": True})),
                encoding="utf-8",
            )
            out_root = tmp / "loss_cfg"
            p = _run_cli("json-to-graph", "--input", str(src_with), "--mode", "lossless", "--output-dir", str(out_root))
            self.assertEqual(p.returncode, 0, p.stderr)
            bundle = Path(json.loads(p.stdout)["output_directory"])
            self.assertEqual(_run_verifier("--source", str(src_with), "--bundle-dir", str(bundle)).returncode, 0)

            meta_p = bundle / "metadata.json"
            orig_meta = json.loads(meta_p.read_text(encoding="utf-8"))

            m_omit = json.loads(json.dumps(orig_meta))
            del m_omit["source_extra_fields"]["max_work"]
            meta_p.write_text(json.dumps(m_omit), encoding="utf-8")
            self.assertNotEqual(_run_verifier("--source", str(src_with), "--bundle-dir", str(bundle)).returncode, 0)

            m_inj = json.loads(json.dumps(orig_meta))
            m_inj["source_extra_fields"]["allow_recovery"] = False
            meta_p.write_text(json.dumps(m_inj), encoding="utf-8")
            self.assertNotEqual(_run_verifier("--source", str(src_with), "--bundle-dir", str(bundle)).returncode, 0)

            m_cid = json.loads(json.dumps(orig_meta))
            m_cid["case_id"] = "wrong_case"
            meta_p.write_text(json.dumps(m_cid), encoding="utf-8")
            self.assertNotEqual(_run_verifier("--source", str(src_with), "--bundle-dir", str(bundle)).returncode, 0)

    def test_m05_concurrent_shared_layout_publication_converges_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            src1 = tmp / "w1.json"
            src2 = tmp / "w2.json"
            src1.write_text(json.dumps(self._sample_apx(case_id="c1")), encoding="utf-8")
            doc2 = self._sample_apx(case_id="c2")
            doc2["query"] = {
                "vertices": [{"id": 0, "label": "qA"}, {"id": 1, "label": "qExtra"}],
                "edges": [{"u": 0, "v": 1, "label": "qeExtra"}],
            }
            src2.write_text(json.dumps(doc2), encoding="utf-8")

            ds_dir = tmp / "shared_ds"
            p0 = _run_cli(
                "json-to-graph", "--input", str(src1), "--mode", "dataset",
                "--dataset-id", "shared_ds", "--query-id", "q0", "--output-dir", str(ds_dir),
            )
            self.assertEqual(p0.returncode, 0, p0.stderr)

            ctx = multiprocessing.get_context("spawn")
            barrier = ctx.Barrier(2)
            out_q: multiprocessing.Queue = ctx.Queue()
            cpath = str(ds_dir / "codec.json")
            procs = [
                ctx.Process(target=_concurrent_dataset_worker, args=(str(src1), str(ds_dir), "q1", cpath, barrier, out_q)),
                ctx.Process(target=_concurrent_dataset_worker, args=(str(src2), str(ds_dir), "q2", cpath, barrier, out_q)),
            ]
            for p in procs:
                p.start()
            for p in procs:
                p.join(timeout=30)
            results = {qid: (rc, so, se) for qid, rc, so, se in [out_q.get(timeout=5) for _ in procs]}
            for qid, (rc, so, se) in results.items():
                self.assertEqual(rc, 0, f"Concurrent dataset run {qid} failed: {se}")
                rdir = json.loads(so)["run_directory"]
                src_used = str(src1) if qid == "q1" else str(src2)
                self.assertEqual(_run_verifier("--source", src_used, "--bundle-dir", rdir, "--codec", cpath).returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
