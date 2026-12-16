#!/usr/bin/env python3
"""
RF40-R2.1 Targeted Correctness Closure (RF40-R2-F01) RED -> GREEN Suite.

Negative controls:
  NC1: Permuted data ID mapping {"kind":"explicit_list","external_ids":[1,0,2]}
  NC2: Permuted query ID mapping {"kind":"explicit_list","external_ids":[1,0]}
  NC3: Missing / null query_vertex_mapping when query_graph is present
  NC4: Wrong sparse identity universe

Positive controls:
  PC1: Valid dense raw registration + readback
  PC2: Valid sparse raw registration (raw_identity_sparse) + readback
  PC3: Query mapping with valid identity explicit_list semantics + readback
  PC4: Data-plus-stream registration without query
  PC5: Previously valid registered dataset readback (including pilot_a)
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
TARGET_ROOT = Path(os.environ.get("RF40_TEST_TARGET_ROOT", str(REPO_ROOT))).resolve()
SCRIPTS_DIR = TARGET_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from converter_codec import ConversionError, DatasetCodec, sha256_hex  # noqa: E402
from convert_graph_format import edge_connectivity_pairs, graph_to_json, read_rapidflow  # noqa: E402
from converter_dataset import register_existing_graph_dataset  # noqa: E402


def _cli(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "convert_graph_format.py"), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def _rewrite_codec_and_manifest(reg_dir: Path, codec_doc: dict, man_doc: dict, *, update_logical_sha: bool = True) -> None:
    codec_path = reg_dir / "codec.json"
    cbytes = (json.dumps(codec_doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    codec_path.write_bytes(cbytes)
    csha = sha256_hex(cbytes)
    man_doc["codec_sha256"] = csha
    man_doc["file_sha256"]["codec_json"] = csha
    if update_logical_sha:
        man_doc["codec_logical_sha256"] = DatasetCodec.from_json_file(codec_path).compute_sha256()
    mbytes = (json.dumps(man_doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    (reg_dir / "manifest.json").write_bytes(mbytes)


class TestRF40R21RegisteredIdentity(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="rf40_r21_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _register_dense_sample(self, name: str = "dense_reg") -> tuple[Path, Path, Path, Path]:
        raw = self.tmp / f"{name}_raw"
        raw.mkdir()
        dg = raw / "data.graph"
        qg = raw / "query.graph"
        sg = raw / "stream.update"
        dg.write_text("v 0 10\nv 1 11\nv 2 10\ne 0 1 5\n", encoding="ascii")
        qg.write_text("v 0 10\nv 1 11\ne 0 1 5\n", encoding="ascii")
        sg.write_text("e 1 2 5\n", encoding="ascii")
        reg_dir = self.tmp / name
        register_existing_graph_dataset(
            dg, sg, qg, 0, reg_dir, dataset_id=name, edge_connectivity_fn=edge_connectivity_pairs,
        )
        return reg_dir, dg, qg, sg

    def _register_sparse_sample(self, name: str = "sparse_reg") -> tuple[Path, Path, Path, Path]:
        raw = self.tmp / f"{name}_raw"
        raw.mkdir()
        dg = raw / "data.graph"
        qg = raw / "query.graph"
        sg = raw / "stream.update"
        dg.write_text("v 10 1\nv 20 2\nv 30 1\ne 10 20 5\n", encoding="ascii")
        qg.write_text("v 10 1\nv 20 2\ne 10 20 5\n", encoding="ascii")
        sg.write_text("e 20 30 5\n", encoding="ascii")
        reg_dir = self.tmp / name
        register_existing_graph_dataset(
            dg, sg, qg, 0, reg_dir, dataset_id=name, edge_connectivity_fn=edge_connectivity_pairs,
        )
        return reg_dir, dg, qg, sg

    # --- NEGATIVE CONTROLS (NC1..NC4) ---

    def test_nc1_permuted_data_vertex_mapping_rejected(self) -> None:
        reg_dir, _, _, _ = self._register_dense_sample("nc1")
        codec = json.loads((reg_dir / "codec.json").read_text(encoding="utf-8"))
        man = json.loads((reg_dir / "manifest.json").read_text(encoding="utf-8"))
        codec["data_vertex_mapping"] = {"kind": "explicit_list", "external_ids": [1, 0, 2]}
        _rewrite_codec_and_manifest(reg_dir, codec, man)

        with self.assertRaises(ConversionError):
            read_rapidflow(reg_dir)
        cp = _cli(["graph-to-json", "--input-dir", str(reg_dir), "--output", str(self.tmp / "nc1_out.json")])
        self.assertNotEqual(cp.returncode, 0, msg=f"RF40-R2-F01 REPRODUCED: permuted data mapping accepted: {cp.stdout}")

    def test_nc2_permuted_query_vertex_mapping_rejected(self) -> None:
        reg_dir, _, _, _ = self._register_dense_sample("nc2")
        codec = json.loads((reg_dir / "codec.json").read_text(encoding="utf-8"))
        man = json.loads((reg_dir / "manifest.json").read_text(encoding="utf-8"))
        man["query_vertex_mapping"] = {"kind": "explicit_list", "external_ids": [1, 0]}
        _rewrite_codec_and_manifest(reg_dir, codec, man)

        with self.assertRaises(ConversionError):
            read_rapidflow(reg_dir)
        cp = _cli(["graph-to-json", "--input-dir", str(reg_dir), "--output", str(self.tmp / "nc2_out.json")])
        self.assertNotEqual(cp.returncode, 0, msg=f"RF40-R2-F01 REPRODUCED: permuted query mapping accepted: {cp.stdout}")

    def test_nc3_missing_query_vertex_mapping_rejected_when_query_present(self) -> None:
        reg_dir, _, _, _ = self._register_dense_sample("nc3")
        codec = json.loads((reg_dir / "codec.json").read_text(encoding="utf-8"))
        man = json.loads((reg_dir / "manifest.json").read_text(encoding="utf-8"))
        man.pop("query_vertex_mapping", None)
        _rewrite_codec_and_manifest(reg_dir, codec, man)

        with self.assertRaises(ConversionError):
            read_rapidflow(reg_dir)
        cp = _cli(["graph-to-json", "--input-dir", str(reg_dir), "--output", str(self.tmp / "nc3_out.json")])
        self.assertNotEqual(cp.returncode, 0, msg=f"RF40-R2-F01 REPRODUCED: missing query_vertex_mapping accepted: {cp.stdout}")

    def test_nc4_wrong_sparse_identity_universe_rejected(self) -> None:
        reg_dir, _, _, _ = self._register_sparse_sample("nc4")
        codec = json.loads((reg_dir / "codec.json").read_text(encoding="utf-8"))
        man = json.loads((reg_dir / "manifest.json").read_text(encoding="utf-8"))
        codec["data_vertex_mapping"] = {"kind": "raw_identity_sparse", "vertex_ids": [10, 20, 99]}
        _rewrite_codec_and_manifest(reg_dir, codec, man)

        with self.assertRaises(ConversionError):
            read_rapidflow(reg_dir)
        cp = _cli(["graph-to-json", "--input-dir", str(reg_dir), "--output", str(self.tmp / "nc4_out.json")])
        self.assertNotEqual(cp.returncode, 0)

    # --- POSITIVE CONTROLS (PC1..PC5) ---

    def test_pc1_valid_dense_raw_registration_and_readback(self) -> None:
        reg_dir, _, _, _ = self._register_dense_sample("pc1")
        raw_out = self.tmp / "pc1_out.json"
        cp = _cli(["graph-to-json", "--input-dir", str(reg_dir), "--output", str(raw_out)])
        self.assertEqual(cp.returncode, 0, cp.stderr)
        restored = json.loads(raw_out.read_text(encoding="utf-8"))
        self.assertEqual([v["id"] for v in restored["initial_graph"]["vertices"]], [0, 1, 2])
        self.assertEqual([v["id"] for v in restored["query"]["vertices"]], [0, 1])

    def test_pc2_valid_sparse_raw_registration_and_readback(self) -> None:
        reg_dir, _, _, _ = self._register_sparse_sample("pc2")
        codec = json.loads((reg_dir / "codec.json").read_text(encoding="utf-8"))
        self.assertEqual(codec["data_vertex_mapping"]["kind"], "raw_identity_sparse")
        raw, rep = read_rapidflow(reg_dir)
        self.assertTrue(rep["graph_file_hashes_verified"])
        self.assertEqual([v["id"] for v in raw["initial_graph"]["vertices"]], [10, 20, 30])
        self.assertEqual([v["id"] for v in raw["query"]["vertices"]], [10, 20])
        self.assertEqual(raw["updates"][0], {"op": "+", "u": 20, "v": 30, "label": 5})

    def test_pc3_identity_explicit_list_accepted_when_semantically_identity(self) -> None:
        reg_dir, _, _, _ = self._register_dense_sample("pc3")
        codec = json.loads((reg_dir / "codec.json").read_text(encoding="utf-8"))
        man = json.loads((reg_dir / "manifest.json").read_text(encoding="utf-8"))
        codec["data_vertex_mapping"] = {"kind": "explicit_list", "external_ids": [0, 1, 2]}
        man["query_vertex_mapping"] = {"kind": "explicit_list", "external_ids": [0, 1]}
        _rewrite_codec_and_manifest(reg_dir, codec, man, update_logical_sha=True)

        raw, rep = read_rapidflow(reg_dir)
        self.assertTrue(rep["graph_file_hashes_verified"])
        self.assertEqual([v["id"] for v in raw["initial_graph"]["vertices"]], [0, 1, 2])
        self.assertEqual([v["id"] for v in raw["query"]["vertices"]], [0, 1])

    def test_pc4_data_plus_stream_registration_without_query(self) -> None:
        raw = self.tmp / "pc4_raw"
        raw.mkdir()
        dg = raw / "data.graph"
        sg = raw / "stream.update"
        dg.write_text("v 0 0\nv 1 1\nv 2 0\ne 0 1 7\n", encoding="ascii")
        sg.write_text("e 1 2 7\n", encoding="ascii")
        reg_dir = self.tmp / "pc4"
        res = register_existing_graph_dataset(dg, sg, None, None, reg_dir, dataset_id="pc4_noq")
        man = json.loads((reg_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertIsNone(man["query_graph_path"])
        self.assertIsNone(man["query_vertex_mapping"])
        self.assertEqual(res["counts"]["stream_updates"], 1)

    def test_pc5_previously_valid_registered_pilot_readback(self) -> None:
        dg = REPO_ROOT / "data/pilots/pilot_a_exact_data.graph"
        sg = REPO_ROOT / "data/pilots/pilot_a_exact_stream.graph"
        qg = REPO_ROOT / "data/pilots/pilot_a_exact_query.graph"
        reg_dir = self.tmp / "pc5_pilot_a"
        register_existing_graph_dataset(
            dg, sg, qg, 0, reg_dir, dataset_id="pilot_a_exact", edge_connectivity_fn=edge_connectivity_pairs,
        )
        out_json = self.tmp / "pilot_a_restored.json"
        rep = graph_to_json(reg_dir, out_json)
        self.assertTrue(rep["graph_file_hashes_verified"])
        doc = json.loads(out_json.read_text(encoding="utf-8"))
        self.assertEqual(doc["case_id"], "pilot_a_exact")


if __name__ == "__main__":
    unittest.main(verbosity=2)
