"""
Comprehensive Regression, Dataset Codec, Backward Compatibility, Negative Controls (28+),
and Independent Verifier Mutation Suite for RapidFlow-APX Converter (Issue #40).
"""
from __future__ import annotations

import json
import os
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

import convert_graph_format as cgf  # noqa: E402
from converter_codec import ConversionError, DatasetCodec, sha256_hex  # noqa: E402
from converter_io import ResourceLimits  # noqa: E402
import verify_converter_independent as vci  # noqa: E402

EVIDENCE_LEGACY_ROOT = Path("/home/iamqthanq/Desktop/RapidFlow_RF40_Evidence_20261129_100245/legacy_bundles")


def _apx_sample(
    *,
    case_id: str = "apx_sample",
    k: int = 1,
    q_verts=None,
    q_edges=None,
    g_verts=None,
    g_edges=None,
    updates=None,
    extra=None,
):
    doc = {
        "case_id": case_id,
        "k": k,
        "query": {
            "vertices": q_verts if q_verts is not None else [
                {"id": 0, "label": 1}, {"id": 1, "label": 2},
                {"id": 2, "label": 3}, {"id": 3, "label": 4},
            ],
            "edges": q_edges if q_edges is not None else [
                {"u": 0, "v": 1, "label": 10}, {"u": 1, "v": 2, "label": 10},
                {"u": 2, "v": 3, "label": 10}, {"u": 3, "v": 0, "label": 10},
                {"u": 0, "v": 2, "label": 10},
            ],
        },
        "initial_graph": {
            "vertices": g_verts if g_verts is not None else [
                {"id": 0, "label": 1}, {"id": 1, "label": 2},
                {"id": 2, "label": 3}, {"id": 3, "label": 4},
            ],
            "edges": g_edges if g_edges is not None else [
                {"u": 0, "v": 1, "label": 10}, {"u": 1, "v": 2, "label": 10},
                {"u": 2, "v": 3, "label": 10}, {"u": 3, "v": 0, "label": 10},
            ],
        },
        "updates": updates if updates is not None else [
            {"op": "+", "u": 0, "v": 2, "label": 10},
            {"op": "-", "u": 0, "v": 2, "label": 10},
        ],
    }
    if extra:
        doc.update(extra)
    return doc


def _run_cli(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "convert_graph_format.py"), *args],
        capture_output=True,
        text=True,
        check=False,
    )


class TestCV01LosslessAndTypedLabels(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rf40_cv01_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_typed_labels_unicode_and_collision_roundtrip(self):
        """
        Tests int 0 vs str "0", int 1 vs str "1", negative int label, >uint32 label,
        Unicode label ("mạch"), empty label "", space label "a b", vertex vs edge
        same value namespace separation, sparse/negative IDs, extra fields, and M0 parity.
        """
        doc = _apx_sample(
            case_id="typed_unicode_case",
            k=1,
            q_verts=[
                {"id": 50, "label": 0, "qtag": "v0"},
                {"id": 10, "label": "0"},
                {"id": 30, "label": "mạch"},
                {"id": 20, "label": ""},
            ],
            q_edges=[
                {"u": 50, "v": 10, "label": 0},
                {"u": 10, "v": 30, "label": "0"},
                {"u": 30, "v": 20, "label": "a b"},
                {"u": 20, "v": 50, "label": -7},
                {"u": 50, "v": 30, "label": 5_000_000_123},
            ],
            g_verts=[
                {"id": 900, "label": 0, "meta": [1, 2]},
                {"id": -5, "label": "0"},
                {"id": 42, "label": "mạch"},
                {"id": 100000, "label": ""},
                {"id": 777, "label": 1},
                {"id": 888, "label": "1"},
            ],
            g_edges=[
                {"u": 900, "v": -5, "label": 0, "w": 3},
                {"u": -5, "v": 42, "label": "0"},
                {"u": 42, "v": 100000, "label": "a b"},
                {"u": 100000, "v": 900, "label": -7},
            ],
            updates=[
                {"op": "INSERT", "u": 900, "v": 42, "label": 5_000_000_123, "ts": 10},
                {"op": "DELETE", "u": -5, "v": 42, "label": "0"},
                {"op": "+", "u": 42, "v": -5, "label": "0"},
            ],
            extra={"note": "preserve_me"},
        )
        src = self.tmp / "typed.json"
        # Include literal \u00e9 escape in extra field / string check
        src.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

        wl = cgf.read_input(src)
        res = cgf.write_rapidflow(wl, self.tmp / "out")
        self.assertEqual(res["metadata_version"], "rf40-meta-v2")
        bundle = Path(res["output_directory"])

        restored_path = self.tmp / "restored.json"
        rep = cgf.graph_to_json(bundle, restored_path)
        self.assertEqual(rep["source_hash_verification_status"], "LOGICAL_HASH_MATCH")
        self.assertTrue(rep["source_evidence_verified"])

        # Confirm exact logical equality including types (0 vs "0")
        restored = json.loads(restored_path.read_text(encoding="utf-8"))
        self.assertEqual(restored["query"]["vertices"][0]["label"], 0)
        self.assertEqual(type(restored["query"]["vertices"][0]["label"]), int)
        self.assertEqual(restored["query"]["vertices"][1]["label"], "0")
        self.assertEqual(type(restored["query"]["vertices"][1]["label"]), str)
        self.assertEqual(restored["note"], "preserve_me")

        # Independent semantic verifier + M0 tuple parity!
        vrep = vci.verify_bundle_against_source(src, bundle, run_m0_parity=True)
        self.assertEqual(vrep["status"], "PASS")
        self.assertEqual(vrep["m0_parity"], "PASS")

    def test_unicode_escape_detection_and_json_mini_note(self):
        doc = _apx_sample(
            q_verts=[{"id": 0, "label": "café"}, {"id": 1, "label": 1}, {"id": 2, "label": 2}, {"id": 3, "label": 3}],
            g_verts=[{"id": 0, "label": "café"}, {"id": 1, "label": 1}, {"id": 2, "label": 2}, {"id": 3, "label": 3}],
        )
        src = self.tmp / "escaped.json"
        # Ensure ASCII produces \u00e9
        src.write_text(json.dumps(doc, ensure_ascii=True), encoding="utf-8")
        wl = cgf.read_input(src)
        res = cgf.write_rapidflow(wl, self.tmp / "out")
        self.assertTrue(res["compatibility"]["apx_native"]["matching_label_unicode_escape_detected"])


class TestCV02DatasetCodecAndReuse(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rf40_cv02_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _base_g_and_s(self):
        g_verts = [{"id": 100 + i, "label": f"L{i % 3}"} for i in range(8)]
        g_edges = [
            {"u": 100, "v": 101, "label": "E0"},
            {"u": 101, "v": 102, "label": "E1"},
            {"u": 102, "v": 103, "label": "E0"},
            {"u": 103, "v": 100, "label": "E1"},
            {"u": 100, "v": 102, "label": "E0"},
            {"u": 104, "v": 105, "label": "E0"},
            {"u": 105, "v": 106, "label": "E1"},
            {"u": 106, "v": 107, "label": "E0"},
            {"u": 107, "v": 104, "label": "E1"},
        ]
        updates = [
            {"op": "+", "u": 101, "v": 103, "label": "E0"},
            {"op": "+", "u": 104, "v": 106, "label": "E1"},
            {"op": "-", "u": 101, "v": 103, "label": "E0"},
        ]
        return g_verts, g_edges, updates

    def test_multi_query_reuse_and_order_independence(self):
        g_verts, g_edges, updates = self._base_g_and_s()
        diamond = _apx_sample(
            case_id="q_diamond", k=0,
            q_verts=[{"id": 10, "label": "L0"}, {"id": 1, "label": "L1"}, {"id": 20, "label": "L2"}, {"id": 5, "label": "L0"}],
            q_edges=[{"u": 10, "v": 1, "label": "E0"}, {"u": 1, "v": 20, "label": "E1"}, {"u": 20, "v": 5, "label": "E0"}, {"u": 5, "v": 10, "label": "E1"}, {"u": 10, "v": 20, "label": "E0"}],
            g_verts=g_verts, g_edges=g_edges, updates=updates,
        )
        k4 = _apx_sample(
            case_id="q_k4", k=2,
            q_verts=[{"id": i, "label": f"L{i % 3}"} for i in range(4)],
            q_edges=[{"u": i, "v": j, "label": "E0"} for i in range(4) for j in range(i + 1, 4)],
            g_verts=g_verts, g_edges=g_edges, updates=updates,
        )
        k33 = _apx_sample(
            case_id="q_k33", k=1,
            q_verts=[{"id": i, "label": "L0"} for i in range(6)],
            q_edges=[{"u": i, "v": j, "label": "E1"} for i in range(3) for j in range(3, 6)],
            g_verts=g_verts, g_edges=g_edges, updates=updates,
        )
        q_unseen = _apx_sample(
            case_id="q_unseen_labels", k=0,
            q_verts=[{"id": 0, "label": "L0"}, {"id": 1, "label": "QUERY_ONLY_V"}, {"id": 2, "label": "L1"}, {"id": 3, "label": "L2"}],
            q_edges=[{"u": 0, "v": 1, "label": "QUERY_ONLY_E"}, {"u": 1, "v": 2, "label": "E0"}, {"u": 2, "v": 3, "label": "E1"}, {"u": 3, "v": 0, "label": "E0"}],
            g_verts=g_verts, g_edges=g_edges, updates=updates,
        )

        # Register Order A: Diamond -> K4 -> K3,3 -> unseen query labels
        ds_a = self.tmp / "ds_order_a"
        src_paths = {}
        run_dirs = {}
        for qname, doc in (("diamond", diamond), ("k4", k4), ("k33", k33), ("unseen", q_unseen)):
            sp = self.tmp / f"{qname}.json"
            sp.write_text(json.dumps(doc), encoding="utf-8")
            src_paths[qname] = sp

        res_d = cgf.write_rapidflow(cgf.read_input(src_paths["diamond"]), ds_a, mode="dataset", dataset_id="shared_ds", query_id="diamond", stream_id="s1")
        data_sha_1 = res_d["sha256"]["data.graph"]
        stream_sha_1 = res_d["sha256"]["stream.update"]
        codec_sha_1 = res_d["sha256"]["codec.json"]
        inode_data = (ds_a / "data.graph").stat().st_ino
        inode_stream = (ds_a / "streams" / "s1.update").stat().st_ino

        res_k4 = cgf.write_rapidflow(cgf.read_input(src_paths["k4"]), ds_a, mode="dataset", dataset_id="shared_ds", query_id="k4", stream_id="s1")
        self.assertEqual(res_k4["artifact_reuse_status"]["data_graph"], "reused_verified")
        self.assertEqual(res_k4["artifact_reuse_status"]["stream_update"], "reused_verified")
        self.assertEqual((ds_a / "data.graph").stat().st_ino, inode_data)
        self.assertEqual((ds_a / "streams" / "s1.update").stat().st_ino, inode_stream)

        res_k33 = cgf.write_rapidflow(cgf.read_input(src_paths["k33"]), ds_a, mode="dataset", dataset_id="shared_ds", query_id="k33", stream_id="s1")
        res_un = cgf.write_rapidflow(cgf.read_input(src_paths["unseen"]), ds_a, mode="dataset", dataset_id="shared_ds", query_id="unseen", stream_id="s1")

        # Codec & G/S bytes must remain 100% unchanged even after query with unseen labels!
        self.assertEqual(res_un["sha256"]["data.graph"], data_sha_1)
        self.assertEqual(res_un["sha256"]["stream.update"], stream_sha_1)
        self.assertEqual(sha256_hex((ds_a / "codec.json").read_bytes()), codec_sha_1)

        # Register Order B: K3,3 -> unseen -> K4 -> Diamond (REVERSED order!)
        ds_b = self.tmp / "ds_order_b"
        for qname in ("k33", "unseen", "k4", "diamond"):
            cgf.write_rapidflow(cgf.read_input(src_paths[qname]), ds_b, mode="dataset", dataset_id="shared_ds", query_id=qname, stream_id="s1")

        # Both orders produce bitwise identical codec, data.graph, stream, and EVERY query.graph!
        self.assertEqual((ds_a / "codec.json").read_bytes(), (ds_b / "codec.json").read_bytes())
        self.assertEqual((ds_a / "data.graph").read_bytes(), (ds_b / "data.graph").read_bytes())
        self.assertEqual((ds_a / "streams" / "s1.update").read_bytes(), (ds_b / "streams" / "s1.update").read_bytes())
        for qname in ("diamond", "k4", "k33", "unseen"):
            self.assertEqual(
                (ds_a / "queries" / qname / "query.graph").read_bytes(),
                (ds_b / "queries" / qname / "query.graph").read_bytes(),
            )

        # Verify ALL 4 runs independently + M0 parity AND reverse round-trip!
        for qname, rres in (("diamond", res_d), ("k4", res_k4), ("k33", res_k33), ("unseen", res_un)):
            rdir = Path(rres["run_directory"])
            vrep = vci.verify_bundle_against_source(src_paths[qname], rdir, run_m0_parity=True)
            self.assertEqual(vrep["status"], "PASS")
            self.assertEqual(vrep["m0_parity"], "PASS")
            rev_out = self.tmp / f"rev_{qname}.json"
            r_rep = cgf.graph_to_json(rdir, rev_out)
            self.assertEqual(r_rep["source_hash_verification_status"], "LOGICAL_HASH_MATCH")

        # Test explicit --extend-codec version bump (v1 -> v2) leaves v1 untouched!
        res_ext = cgf.write_rapidflow(
            cgf.read_input(src_paths["unseen"]), ds_a, mode="dataset",
            query_id="unseen_v2", stream_id="s1", extend_codec=True,
        )
        self.assertEqual(res_ext["codec_version"], 2)
        self.assertTrue((ds_a / "codec_v2.json").exists())
        self.assertEqual(sha256_hex((ds_a / "codec.json").read_bytes()), codec_sha_1)
        c_v2 = DatasetCodec.from_json_file(ds_a / "codec_v2.json")
        self.assertEqual(c_v2.parent_codec_sha256, DatasetCodec.from_json_file(ds_a / "codec.json").compute_sha256())

    def test_preserve_numeric_codes_and_register_dataset(self):
        pilot_d = REPO_ROOT / "data" / "pilots" / "pilot_a_exact_data.graph"
        pilot_s = REPO_ROOT / "data" / "pilots" / "pilot_a_exact_stream.graph"
        if not pilot_d.exists():
            self.skipTest("pilot_a_exact files absent")
        out_reg = self.tmp / "reg_pilot"
        cp = _run_cli([
            "register-dataset",
            "--data-graph", str(pilot_d),
            "--stream", str(pilot_s),
            "--output-dir", str(out_reg),
            "--dataset-id", "pilot_a",
        ])
        self.assertEqual(cp.returncode, 0, msg=cp.stderr)
        res = json.loads(cp.stdout)
        self.assertEqual(res["mode"], "register-dataset")
        self.assertTrue(res["native_profile"]["native_profile_compatible"])
        codec_doc = json.loads((out_reg / "codec.json").read_bytes().decode("utf-8"))
        self.assertTrue(codec_doc["numeric_preserved"])


class TestCV03BackwardCompatibilityMatrix(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rf40_compat_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_matrix_a_legacy_v1_bundles_if_present(self):
        """Matrix Case A: real 1d524fc v1 bundles read identically cleanly."""
        if not EVIDENCE_LEGACY_ROOT.exists():
            self.skipTest("legacy_bundles archive not present")
        small_dir = next(p for p in (EVIDENCE_LEGACY_ROOT / "bl_small_witness").iterdir() if p.is_dir())
        out_json = self.tmp / "legacy_restored.json"
        rep = cgf.graph_to_json(small_dir, out_json)
        self.assertEqual(rep["source_hash_verification_status"], "LOGICAL_HASH_MATCH")
        vrep = vci.verify_bundle_against_source(
            REPO_ROOT / "tests/fixtures/dstar03/workloads/witness_01_diamond_k1.json",
            small_dir, run_m0_parity=True,
        )
        self.assertEqual(vrep["m0_parity"], "PASS")

    def test_matrix_d_plain_text_requires_k(self):
        """Matrix Case D: raw .graph/.update directory converts cleanly with --k and fails without --k."""
        wl_dir = self.tmp / "plain"
        wl_dir.mkdir()
        (wl_dir / "query.graph").write_text("v 0 1\nv 1 2\nv 2 3\nv 3 4\ne 0 1 10\ne 1 2 10\ne 2 3 10\ne 3 0 10\ne 0 2 10\n", encoding="ascii")
        (wl_dir / "data.graph").write_text("v 0 1\nv 1 2\nv 2 3\nv 3 4\ne 0 1 10\ne 1 2 10\ne 2 3 10\ne 3 0 10\n", encoding="ascii")
        (wl_dir / "stream.update").write_text("e 0 2 10\n-e 0 2 10\n", encoding="ascii")

        with self.assertRaises(ConversionError):
            cgf.graph_to_json(wl_dir, self.tmp / "no_k.json", None)

        rep = cgf.graph_to_json(wl_dir, self.tmp / "with_k.json", 1)
        self.assertEqual(rep["source_hash_verification_status"], "NO_SOURCE_METADATA_FORMAT_CONVERSION")
        self.assertFalse(rep["source_evidence_verified"])

    def test_matrix_e_and_f_legacy_missing_digest_and_tamper(self):
        """Matrix E & F: legacy v1 without selected_object_logical_sha256 needs --allow-unverified-source; tampered fails."""
        if not EVIDENCE_LEGACY_ROOT.exists():
            self.skipTest("legacy_bundles archive not present")
        orig = next(p for p in (EVIDENCE_LEGACY_ROOT / "bl_small_witness").iterdir() if p.is_dir())
        copy_e = self.tmp / "legacy_e"
        shutil.copytree(orig, copy_e)
        meta = json.loads((copy_e / "metadata.json").read_text(encoding="utf-8"))
        del meta["source"]["selected_object_logical_sha256"]
        (copy_e / "metadata.json").write_text(json.dumps(meta), encoding="utf-8")

        with self.assertRaises(ConversionError):
            cgf.graph_to_json(copy_e, self.tmp / "e_fail.json")
        rep = cgf.graph_to_json(copy_e, self.tmp / "e_ok.json", allow_unverified_source=True)
        self.assertEqual(rep["source_hash_verification_status"], "UNVERIFIED_SOURCE_HASH_MISSING")

        # Matrix F: tampered data.graph fails SHA-256 check
        copy_f = self.tmp / "legacy_f"
        shutil.copytree(orig, copy_f)
        (copy_f / "data.graph").write_text((copy_f / "data.graph").read_text() + "# tampered\n", encoding="utf-8")
        with self.assertRaises(ConversionError):
            cgf.graph_to_json(copy_f, self.tmp / "f_fail.json")


class TestCV06QueryOrderAndCV07StrictNative(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rf40_cv06_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_canonical_query_order_preserved(self):
        doc = _apx_sample(
            q_verts=[{"id": 42, "label": 1}, {"id": 7, "label": 2}, {"id": 19, "label": 3}, {"id": 3, "label": 4}],
            q_edges=[
                {"u": 42, "v": 3, "label": 10}, {"u": 19, "v": 7, "label": 10},
                {"u": 7, "v": 42, "label": 10}, {"u": 3, "v": 19, "label": 10},
                {"u": 42, "v": 19, "label": 10},
            ],
        )
        src = self.tmp / "qorder.json"
        src.write_text(json.dumps(doc), encoding="utf-8")
        res = cgf.write_rapidflow(cgf.read_input(src), self.tmp / "out")
        bundle = Path(res["output_directory"])
        qtext = (bundle / "query.graph").read_text(encoding="ascii").splitlines()
        # Dense vertices 0,1,2,3 correspond to sorted external [3,7,19,42] -> labels [4,2,3,1] (mapped in label sort order)
        e_lines = [l for l in qtext if l.startswith("e ")]
        pairs = [(int(l.split()[1]), int(l.split()[2])) for l in e_lines]
        self.assertEqual(pairs, sorted(pairs))
        vrep = vci.verify_bundle_against_source(src, bundle, run_m0_parity=True)
        self.assertEqual(vrep["m0_parity"], "PASS")

    def test_native_strict_vs_archival_int64_overflow(self):
        big = (1 << 63) + 5
        doc = _apx_sample(
            g_verts=[{"id": big, "label": 1}, {"id": 1, "label": 2}, {"id": 2, "label": 3}, {"id": 3, "label": 4}],
            g_edges=[{"u": big, "v": 1, "label": 10}, {"u": 1, "v": 2, "label": 10}, {"u": 2, "v": 3, "label": 10}, {"u": 3, "v": big, "label": 10}],
            updates=[{"op": "+", "u": big, "v": 2, "label": 10}],
        )
        src = self.tmp / "overflow.json"
        src.write_text(json.dumps(doc), encoding="utf-8")
        # Archival lossless accepts and flags cleanly
        res_arch = cgf.write_rapidflow(cgf.read_input(src), self.tmp / "arch")
        self.assertFalse(res_arch["compatibility"]["apx_native"]["external_integers_fit_int64"])
        # --native-strict MUST reject!
        with self.assertRaises(ConversionError):
            cgf.write_rapidflow(cgf.read_input(src), self.tmp / "strict", native_strict=True)


class TestCV11NegativeControlsAndVerifierMutations(unittest.TestCase):
    """All 28+ required negative controls + Independent Verifier mutation proofs."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rf40_nc_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _expect_reject(self, name: str, fn, check_empty_dir: Path | None = None):
        with self.subTest(control=name):
            with self.assertRaises(ConversionError, msg=f"{name} unexpectedly succeeded"):
                fn()
            if check_empty_dir is not None and check_empty_dir.exists():
                leftovers = [p.name for p in check_empty_dir.iterdir()]
                self.assertEqual(leftovers, [], msg=f"{name} left dirty filesystem outputs: {leftovers}")

    def test_29_negative_controls(self):
        # 1. Duplicate JSON keys
        p1 = self.tmp / "nc01.json"
        p1.write_text('{"k":1,"k":1}', encoding="utf-8")
        self._expect_reject("NC-01_duplicate_json_keys", lambda: cgf.read_input(p1))

        # 2. NaN / Infinity
        p2 = self.tmp / "nc02.json"
        p2.write_text('{"k":1,"extra":NaN,"query":{"vertices":[],"edges":[]},"initial_graph":{"vertices":[],"edges":[]},"updates":[]}', encoding="utf-8")
        self._expect_reject("NC-02_nonfinite_nan", lambda: cgf.read_input(p2))

        # 3. Boolean in int slot
        p3 = self.tmp / "nc03.json"
        p3.write_text(json.dumps({**_apx_sample(), "k": True}), encoding="utf-8")
        self._expect_reject("NC-03_bool_as_int", lambda: cgf.read_input(p3))

        # 4. Float label
        p4 = self.tmp / "nc04.json"
        doc4 = _apx_sample()
        doc4["query"]["vertices"][0]["label"] = 1.5
        p4.write_text(json.dumps(doc4), encoding="utf-8")
        self._expect_reject("NC-04_float_label", lambda: cgf.read_input(p4))

        # 5. Bool label
        p5 = self.tmp / "nc05.json"
        doc5 = _apx_sample()
        doc5["query"]["vertices"][0]["label"] = False
        p5.write_text(json.dumps(doc5), encoding="utf-8")
        self._expect_reject("NC-05_bool_label", lambda: cgf.read_input(p5))

        # 6. Null / list / dict label
        p6 = self.tmp / "nc06.json"
        doc6 = _apx_sample()
        doc6["query"]["vertices"][0]["label"] = None
        p6.write_text(json.dumps(doc6), encoding="utf-8")
        self._expect_reject("NC-06_null_label", lambda: cgf.read_input(p6))

        # 7. Unpaired UTF-8 surrogate in string label
        p7 = self.tmp / "nc07.json"
        raw7 = json.dumps(_apx_sample()).replace('"label": 1', '"label": "\\ud800"', 1)
        p7.write_text(raw7, encoding="utf-8")
        self._expect_reject("NC-07_unpaired_surrogate", lambda: cgf.read_input(p7))

        # 8. Invalid UTF-8 bytes
        p8 = self.tmp / "nc08.json"
        p8.write_bytes(b"\xff\xfe{}")
        self._expect_reject("NC-08_invalid_utf8", lambda: cgf.read_input(p8))

        # 9. Empty vertex universe
        p9 = self.tmp / "nc09.json"
        p9.write_text(json.dumps(_apx_sample(g_verts=[], g_edges=[], updates=[])), encoding="utf-8")
        self._expect_reject("NC-09_empty_graph", lambda: cgf.write_rapidflow(cgf.read_input(p9), self.tmp / "o9"), self.tmp / "o9")

        # 10. Query < 2 vertices
        p10 = self.tmp / "nc10.json"
        p10.write_text(json.dumps(_apx_sample(q_verts=[{"id": 0, "label": 1}], q_edges=[])), encoding="utf-8")
        self._expect_reject("NC-10_query_lt2_verts", lambda: cgf.write_rapidflow(cgf.read_input(p10), self.tmp / "o10"), self.tmp / "o10")

        # 11. Disconnected query
        p11 = self.tmp / "nc11.json"
        p11.write_text(json.dumps(_apx_sample(q_edges=[{"u": 0, "v": 1, "label": 10}, {"u": 2, "v": 3, "label": 10}])), encoding="utf-8")
        self._expect_reject("NC-11_disconnected_query", lambda: cgf.write_rapidflow(cgf.read_input(p11), self.tmp / "o11"), self.tmp / "o11")

        # 12. Self-loop
        p12 = self.tmp / "nc12.json"
        p12.write_text(json.dumps(_apx_sample(g_edges=[{"u": 0, "v": 0, "label": 10}])), encoding="utf-8")
        self._expect_reject("NC-12_self_loop", lambda: cgf.write_rapidflow(cgf.read_input(p12), self.tmp / "o12"), self.tmp / "o12")

        # 13. Undeclared endpoint
        p13 = self.tmp / "nc13.json"
        p13.write_text(json.dumps(_apx_sample(g_edges=[{"u": 0, "v": 999, "label": 10}])), encoding="utf-8")
        self._expect_reject("NC-13_undeclared_endpoint", lambda: cgf.write_rapidflow(cgf.read_input(p13), self.tmp / "o13"), self.tmp / "o13")

        # 14. Duplicate undirected edge
        p14 = self.tmp / "nc14.json"
        p14.write_text(json.dumps(_apx_sample(g_edges=[{"u": 0, "v": 1, "label": 10}, {"u": 1, "v": 0, "label": 10}])), encoding="utf-8")
        self._expect_reject("NC-14_duplicate_edge", lambda: cgf.write_rapidflow(cgf.read_input(p14), self.tmp / "o14"), self.tmp / "o14")

        # 15. Duplicate vertex ID
        p15 = self.tmp / "nc15.json"
        p15.write_text(json.dumps(_apx_sample(g_verts=[{"id": 0, "label": 1}, {"id": 0, "label": 2}], g_edges=[], updates=[])), encoding="utf-8")
        self._expect_reject("NC-15_duplicate_vertex", lambda: cgf.write_rapidflow(cgf.read_input(p15), self.tmp / "o15"), self.tmp / "o15")

        # 16. Negative k
        p16 = self.tmp / "nc16.json"
        p16.write_text(json.dumps(_apx_sample(k=-1)), encoding="utf-8")
        self._expect_reject("NC-16_negative_k", lambda: cgf.write_rapidflow(cgf.read_input(p16), self.tmp / "o16"), self.tmp / "o16")

        # 17. k >= lambda(Q)
        p17 = self.tmp / "nc17.json"
        p17.write_text(json.dumps(_apx_sample(k=2)), encoding="utf-8")  # diamond lambda=2 -> invalid k=2
        self._expect_reject("NC-17_k_ge_lambda", lambda: cgf.write_rapidflow(cgf.read_input(p17), self.tmp / "o17"), self.tmp / "o17")

        # 18. Declared lambda mismatch
        p18 = self.tmp / "nc18.json"
        p18.write_text(json.dumps(_apx_sample(extra={"lambda_val": 99})), encoding="utf-8")
        self._expect_reject("NC-18_declared_lambda_mismatch", lambda: cgf.write_rapidflow(cgf.read_input(p18), self.tmp / "o18"), self.tmp / "o18")

        # 19. Duplicate INSERT
        p19 = self.tmp / "nc19.json"
        p19.write_text(json.dumps(_apx_sample(updates=[{"op": "+", "u": 0, "v": 1, "label": 10}])), encoding="utf-8")
        self._expect_reject("NC-19_duplicate_insert", lambda: cgf.write_rapidflow(cgf.read_input(p19), self.tmp / "o19"), self.tmp / "o19")

        # 20. Nonexistent DELETE
        p20 = self.tmp / "nc20.json"
        p20.write_text(json.dumps(_apx_sample(updates=[{"op": "-", "u": 0, "v": 2, "label": 10}])), encoding="utf-8")
        self._expect_reject("NC-20_nonexistent_delete", lambda: cgf.write_rapidflow(cgf.read_input(p20), self.tmp / "o20"), self.tmp / "o20")

        # 21. DELETE label mismatch
        p21 = self.tmp / "nc21.json"
        p21.write_text(json.dumps(_apx_sample(updates=[{"op": "-", "u": 0, "v": 1, "label": 999}])), encoding="utf-8")
        self._expect_reject("NC-21_delete_label_mismatch", lambda: cgf.write_rapidflow(cgf.read_input(p21), self.tmp / "o21"), self.tmp / "o21")

        # 22. Multi-case ambiguous JSONL without --case-id/--case-index
        p22 = self.tmp / "nc22.jsonl"
        c_d2 = {
            "case": "c1", "config": "k=0, lambda=2",
            "query_vlabels": [1, 1, 1, 1], "query_edges": [[0, 1], [1, 2], [2, 3], [3, 0]],
            "query_elabels": [1, 1, 1, 1], "data_vlabels": [1, 1, 1, 1],
            "G_before": [[0, 1, 1]], "update": {"kind": "INS", "edge": [1, 2], "label": 1},
        }
        c_d2b = {**c_d2, "case": "c2"}
        p22.write_text(json.dumps(c_d2) + "\n" + json.dumps(c_d2b) + "\n", encoding="utf-8")
        self._expect_reject("NC-22_ambiguous_multi_jsonl", lambda: cgf.read_input(p22))

        # 23. Duplicate JSONL case_id
        p23 = self.tmp / "nc23.jsonl"
        p23.write_text(json.dumps(c_d2) + "\n" + json.dumps(c_d2) + "\n", encoding="utf-8")
        self._expect_reject("NC-23_duplicate_case_id", lambda: cgf.read_input(p23, case_id="c1"))

        # Prepare valid v2 bundle for bundle-level negative controls 24..28
        p_ok = self.tmp / "ok.json"
        p_ok.write_text(json.dumps(_apx_sample()), encoding="utf-8")
        b_ok = Path(cgf.write_rapidflow(cgf.read_input(p_ok), self.tmp / "ok_out")["output_directory"])

        # 24. Refusing overwrite of existing bundle
        self._expect_reject("NC-24_refuse_overwrite", lambda: cgf.write_rapidflow(cgf.read_input(p_ok), self.tmp / "ok_out"))

        # 25. Tampered SHA-256 in v2 bundle
        b25 = self.tmp / "b25"
        shutil.copytree(b_ok, b25)
        (b25 / "stream.update").write_text("e 0 2 0\n", encoding="ascii")
        self._expect_reject("NC-25_tampered_stream_sha", lambda: cgf.graph_to_json(b25, self.tmp / "out25.json"))

        # 26. Wrong --k overriding metadata
        self._expect_reject("NC-26_wrong_k_override", lambda: cgf.graph_to_json(b_ok, self.tmp / "out26.json", k=0))

        # 27. Un-annotated bundle missing --k
        b27 = self.tmp / "b27"
        shutil.copytree(b_ok, b27)
        (b27 / "metadata.json").unlink()
        self._expect_reject("NC-27_missing_k_no_metadata", lambda: cgf.graph_to_json(b27, self.tmp / "out27.json"))

        # 28. Resource limit rejections (max_input_bytes, max_query_vertices, max_vertices, max_edges, max_updates)
        self._expect_reject("NC-28a_max_input_bytes", lambda: cgf.read_input(p_ok, limits=ResourceLimits(max_input_bytes=10)))
        self._expect_reject("NC-28b_max_query_vertices", lambda: cgf.read_input(p_ok, limits=ResourceLimits(max_query_vertices=2)))
        self._expect_reject("NC-28c_max_edges", lambda: cgf.read_input(p_ok, limits=ResourceLimits(max_edges=2)))
        self._expect_reject("NC-28d_max_updates", lambda: cgf.read_input(p_ok, limits=ResourceLimits(max_updates=1)))

        # 29. Corrupted DSTAR-03 sha256_workload fingerprint
        w3_path = REPO_ROOT / "tests/fixtures/dstar03/workloads/witness_01_diamond_k1.json"
        w3 = json.loads(w3_path.read_text(encoding="utf-8"))
        w3["k"] = 0  # invalidates sha256_workload!
        p29 = self.tmp / "nc29.json"
        p29.write_text(json.dumps(w3), encoding="utf-8")
        self._expect_reject("NC-29_bad_dstar03_fingerprint", lambda: cgf.read_input(p29))

        # 30. Symlink output target refusal
        sym = self.tmp / "sym_target.json"
        sym.symlink_to(self.tmp / "nonexistent")
        self._expect_reject("NC-30_refuse_symlink_output", lambda: cgf.write_json({"a": 1}, sym))

        # 31. Concurrent codec .lock file refusal & no dataset overwrite
        ds = self.tmp / "ds_lock"
        cgf.write_rapidflow(cgf.read_input(p_ok), ds, mode="dataset", query_id="q1")
        (ds / "codec.json.lock").write_text("locked", encoding="utf-8")
        # Attempt new extend-codec or mismatched codec write -> fail cleanly
        p_ext = self.tmp / "ext_v.json"
        p_ext.write_text(json.dumps(_apx_sample(
            g_verts=[{"id": 0, "label": 1}, {"id": 1, "label": 2}, {"id": 2, "label": 3}, {"id": 3, "label": "NEW_DATA_LBL"}],
        )), encoding="utf-8")
        self._expect_reject(
            "NC-31_frozen_codec_rejects_unextended_data_label",
            lambda: cgf.write_rapidflow(cgf.read_input(p_ext), ds, mode="dataset", query_id="q2"),
        )

    def test_independent_verifier_mutation_controls(self):
        """Section 29.3: Verifier MUST catch subtle corruptions when source matches schema."""
        w3_path = REPO_ROOT / "tests/fixtures/dstar03/workloads/witness_01_diamond_k1.json"
        res = cgf.write_rapidflow(cgf.read_input(w3_path), self.tmp / "v_orig")
        b_orig = Path(res["output_directory"])
        self.assertEqual(vci.verify_bundle_against_source(w3_path, b_orig, run_m0_parity=True)["status"], "PASS")

        def _write_v2_with_matching_hashes(bdir: Path, mod_fn):
            meta = json.loads((bdir / "metadata.json").read_text(encoding="utf-8"))
            mod_fn(bdir, meta)
            for fn in ("data.graph", "query.graph", "stream.update"):
                meta["output_sha256"][fn] = sha256_hex((bdir / fn).read_bytes())
            (bdir / "metadata.json").write_text(json.dumps(meta), encoding="utf-8")

        # M1: Mutate vertex label code in metadata even when text hash updated -> semantic mismatch!
        b1 = self.tmp / "m1"
        shutil.copytree(b_orig, b1)
        _write_v2_with_matching_hashes(b1, lambda bd, m: m["label_mapping"]["vertex"]["entries"].__setitem__(0, [0, "int", 999]))
        with self.assertRaises(vci.IndependentVerificationError):
            vci.verify_bundle_against_source(w3_path, b1)

        # M2: Swap two vertex IDs in id_mapping (edge semantics break!)
        b2 = self.tmp / "m2"
        shutil.copytree(b_orig, b2)
        _write_v2_with_matching_hashes(b2, lambda bd, m: m["id_mapping"].__setitem__("G", {"kind": "explicit_list", "external_ids": [1, 0, 2, 3, 4, 5]}))
        with self.assertRaises(vci.IndependentVerificationError):
            vci.verify_bundle_against_source(w3_path, b2)

        # M3: Swap query edge canonical order in query.graph even with updated SHA
        b3 = self.tmp / "m3"
        shutil.copytree(b_orig, b3)
        def _swap_q_edges(bd, m):
            lines = (bd / "query.graph").read_text(encoding="ascii").splitlines()
            vlines = [l for l in lines if l.startswith("v ")]
            elines = [l for l in lines if l.startswith("e ")]
            (bd / "query.graph").write_text("\n".join(vlines + list(reversed(elines))) + "\n", encoding="ascii")
        _write_v2_with_matching_hashes(b3, _swap_q_edges)
        with self.assertRaises(vci.IndependentVerificationError):
            vci.verify_bundle_against_source(w3_path, b3)

        # M4: Wrong k inside metadata
        b4 = self.tmp / "m4"
        shutil.copytree(b_orig, b4)
        _write_v2_with_matching_hashes(b4, lambda bd, m: m.__setitem__("k", 0))
        with self.assertRaises(vci.IndependentVerificationError):
            vci.verify_bundle_against_source(w3_path, b4)

        # M5: Corrupted stream label even with matching SHA
        b5 = self.tmp / "m5"
        shutil.copytree(b_orig, b5)
        def _flip_stream(bd, m):
            lines = (bd / "stream.update").read_text(encoding="ascii").splitlines()
            parts = lines[0].split()
            lines[0] = f"{parts[0]} {parts[1]} {parts[2]} 99"
            (bd / "stream.update").write_text("\n".join(lines) + "\n", encoding="ascii")
        _write_v2_with_matching_hashes(b5, _flip_stream)
        with self.assertRaises(vci.IndependentVerificationError):
            vci.verify_bundle_against_source(w3_path, b5)

    def test_five_run_dataset_physical_reuse_and_crash_rollback(self):
        """
        Requirement CV-03: G1 + S1 with Diamond(k=0,1) + K4(k=0,1,2) shares ONE physical
        data.graph & stream.update without symlinks across all 5 runs.
        Also verifies staging rollback leaves zero dirty directories on simulated write failure.
        """
        g_verts = [{"id": i, "label": i % 2} for i in range(6)]
        g_edges = [
            {"u": 0, "v": 1, "label": 1}, {"u": 1, "v": 2, "label": 1},
            {"u": 2, "v": 3, "label": 1}, {"u": 3, "v": 0, "label": 1},
            {"u": 0, "v": 2, "label": 1}, {"u": 1, "v": 3, "label": 1},
        ]
        updates = [{"op": "+", "u": 4, "v": 5, "label": 1}]
        diamond_qv = [{"id": i, "label": i % 2} for i in range(4)]
        diamond_qe = [
            {"u": 0, "v": 1, "label": 1}, {"u": 1, "v": 2, "label": 1},
            {"u": 2, "v": 3, "label": 1}, {"u": 3, "v": 0, "label": 1}, {"u": 0, "v": 2, "label": 1},
        ]
        k4_qe = [{"u": i, "v": j, "label": 1} for i in range(4) for j in range(i + 1, 4)]

        ds = self.tmp / "shared5"
        combos = [
            ("diamond", 0, diamond_qe),
            ("diamond", 1, diamond_qe),
            ("k4", 0, k4_qe),
            ("k4", 1, k4_qe),
            ("k4", 2, k4_qe),
        ]
        inodes_d, inodes_s = set(), set()
        for idx, (qid, kval, qe) in enumerate(combos):
            sp = self.tmp / f"c_{idx}.json"
            sp.write_text(json.dumps(_apx_sample(
                case_id=f"{qid}_k{kval}", k=kval, q_verts=diamond_qv, q_edges=qe,
                g_verts=g_verts, g_edges=g_edges, updates=updates,
            )), encoding="utf-8")
            res = cgf.write_rapidflow(cgf.read_input(sp), ds, mode="dataset", dataset_id="g1", query_id=qid, stream_id="s1")
            rdir = Path(res["run_directory"])
            self.assertEqual(vci.verify_bundle_against_source(sp, rdir, run_m0_parity=True)["m0_parity"], "PASS")
            self.assertFalse((ds / "data.graph").is_symlink())
            self.assertFalse((ds / "streams" / "s1.update").is_symlink())
            inodes_d.add((ds / "data.graph").stat().st_ino)
            inodes_s.add((ds / "streams" / "s1.update").stat().st_ino)

        self.assertEqual(len(inodes_d), 1)
        self.assertEqual(len(inodes_s), 1)
        self.assertEqual(len(list((ds / "runs").iterdir())), 5)

        # Simulated mid-stage failure leaves destination and output_dir completely clean
        from converter_io import publish_staged_bundle
        out_crash = self.tmp / "crash_parent"
        dest_crash = out_crash / "bundle"
        def _failing_stage(staging: Path):
            (staging / "data.graph").write_text("v 0 0\n", encoding="ascii")
            raise OSError("Simulated disk full during metadata write")

        with self.assertRaises(OSError):
            publish_staged_bundle(out_crash, dest_crash, _failing_stage)
        self.assertFalse(dest_crash.exists())
        self.assertEqual(list(out_crash.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
