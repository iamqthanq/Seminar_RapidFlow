#!/usr/bin/env python3
"""
Independent Semantic Verifier for RapidFlow-APX Graph-JSON Converter (Issue #40).

STRICT INDEPENDENCE CONTRACT (Section 29.1):
- Does NOT import `convert_graph_format`, `converter_codec`, `converter_io`, or `converter_dataset`.
- Uses only Python standard library + optional independent M0 oracle (`scripts/dstar_oracle.py`).
- Independently parses source JSON/JSONL, converted text files (data.graph, query.graph,
  stream.update), and codec/metadata/manifest files, then verifies semantic equivalence,
  dynamic graph state evolution G0 -> G1 -> ... -> Gt, query vertex/edge ordering,
  and M0 ENTERED/EXITED tuple parity on small workloads.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent


class IndependentVerificationError(AssertionError):
    """Raised when independent verification detects any structural or semantic mismatch."""


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _typed(val: Any) -> tuple[str, Any]:
    if type(val) is int:
        return ("int", val)
    if type(val) is str:
        return ("str", val)
    raise IndependentVerificationError(f"Unsupported label type: {type(val).__name__}")


def _parse_json_unique(text: str) -> Any:
    def _pairs(items):
        d = {}
        for k, v in items:
            if k in d:
                raise IndependentVerificationError(f"Duplicate JSON key: {k!r}")
            d[k] = v
        return d

    return json.loads(text, object_pairs_hook=_pairs)


def load_source_case(source_path: Path, case_id: str | None = None, case_index: int | None = None) -> tuple[str, dict]:
    raw_text = source_path.read_text(encoding="utf-8-sig")
    if source_path.suffix.lower() == ".jsonl":
        records = []
        for idx, line in enumerate(raw_text.splitlines()):
            if line.strip():
                records.append(_parse_json_unique(line))
        if case_index is not None:
            raw = records[case_index]
        elif case_id is not None:
            hits = [r for r in records if str(r.get("case")) == case_id]
            if len(hits) != 1:
                raise IndependentVerificationError(f"Expected 1 JSONL match for {case_id!r}, got {len(hits)}")
            raw = hits[0]
        else:
            if len(records) != 1:
                raise IndependentVerificationError("Ambiguous JSONL without case selector")
            raw = records[0]
        return "dstar02", raw

    doc = _parse_json_unique(raw_text)
    if "cases" in doc:
        cases = doc["cases"]
        if case_index is not None:
            raw = cases[case_index]
        elif case_id is not None:
            hits = [c for c in cases if str(c.get("case_id")) == case_id]
            if len(hits) != 1:
                raise IndependentVerificationError(f"Expected 1 manifest match for {case_id!r}, got {len(hits)}")
            raw = hits[0]
        else:
            if len(cases) != 1:
                raise IndependentVerificationError("Ambiguous manifest without case selector")
            raw = cases[0]
        return "apx", raw

    if any(k in doc for k in ("query_edges", "query_vlabels", "G_before")):
        return "dstar02", doc
    if "stream" in doc:
        return "dstar03", doc
    if "updates" in doc:
        return "apx", doc
    raise IndependentVerificationError("Unrecognized source JSON schema")


def extract_source_semantics(schema: str, raw: dict) -> dict[str, Any]:
    if schema == "dstar02":
        m = re.findall(r"(?<!\w)k\s*=\s*([+-]?[0-9]+)(?=\s|[(),;]|$)", raw["config"])
        if len(m) != 1:
            raise IndependentVerificationError("Cannot parse k in DSTAR-02 config")
        k_val = int(m[0])
        q_v = {i: lbl for i, lbl in enumerate(raw["query_vlabels"])}
        q_e = []
        for (u, v), lbl in zip(raw["query_edges"], raw["query_elabels"]):
            q_e.append((u, v, lbl))
        g_v = {i: lbl for i, lbl in enumerate(raw["data_vlabels"])}
        g_e = [(u, v, lbl) for u, v, lbl in raw["G_before"]]
        upd = raw["update"]
        op = "INSERT" if upd["kind"] == "INS" else "DELETE"
        updates = [(op, upd["edge"][0], upd["edge"][1], upd["label"])]
        cid = raw.get("case", "case")
    elif schema == "dstar03":
        k_val = int(raw["k"])
        q_v = {int(k): v for k, v in raw["query"]["vertices"].items()}
        q_e = [(u, v, lbl) for u, v, lbl in raw["query"]["edges"]]
        g_v = {int(k): v for k, v in raw["initial_graph"]["vertices"].items()}
        g_e = [(u, v, lbl) for u, v, lbl in raw["initial_graph"]["edges"]]
        updates = [(u["operation"], u["edge"][0], u["edge"][1], u["label"]) for u in raw["stream"]]
        cid = raw.get("workload_id", "workload")
    else:  # apx
        k_val = int(raw["k"])
        q_v = {v["id"]: v["label"] for v in raw["query"]["vertices"]}
        q_e = [(e["u"], e["v"], e["label"]) for e in raw["query"]["edges"]]
        g_v = {v["id"]: v["label"] for v in raw["initial_graph"]["vertices"]}
        g_e = [(e["u"], e["v"], e["label"]) for e in raw["initial_graph"]["edges"]]
        op_map = {"+": "INSERT", "INSERT": "INSERT", "INS": "INSERT",
                  "-": "DELETE", "DELETE": "DELETE", "DEL": "DELETE"}
        updates = [(op_map[u["op"]], u["u"], u["v"], u["label"]) for u in raw["updates"]]
        cid = raw.get("case_id", "workload")

    exec_cfg = {}
    for key_cfg in ("max_work", "continue_on_error", "allow_recovery"):
        if key_cfg in raw:
            exec_cfg[key_cfg] = raw[key_cfg]

    return {
        "schema": schema,
        "case_id": cid,
        "k": k_val,
        "exec_cfg": exec_cfg,
        "q_vertices": q_v,
        "q_edges": q_e,
        "g_vertices": g_v,
        "g_edges": g_e,
        "updates": updates,
    }


def parse_rapidflow_graph_file(path: Path) -> tuple[dict[int, int], list[tuple[int, int, int]]]:
    verts: dict[int, int] = {}
    edges: list[tuple[int, int, int]] = []
    seen_e = set()
    for lineno, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#") or s == "c" or s.startswith("c "):
            continue
        toks = s.split()
        if toks[0] == "v" and len(toks) == 3:
            vid, lbl = int(toks[1]), int(toks[2])
            if vid in verts:
                raise IndependentVerificationError(f"{path.name}:{lineno}: duplicate vertex {vid}")
            verts[vid] = lbl
        elif toks[0] == "e" and len(toks) == 4:
            u, v, lbl = int(toks[1]), int(toks[2]), int(toks[3])
            if u == v or u not in verts or v not in verts:
                raise IndependentVerificationError(f"{path.name}:{lineno}: invalid edge endpoints {u},{v}")
            key = (min(u, v), max(u, v))
            if key in seen_e:
                raise IndependentVerificationError(f"{path.name}:{lineno}: duplicate edge {key}")
            seen_e.add(key)
            edges.append((u, v, lbl))
        else:
            raise IndependentVerificationError(f"{path.name}:{lineno}: bad token {s!r}")
    return verts, edges


def parse_rapidflow_stream_file(path: Path) -> list[tuple[str, int, int, int]]:
    out = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#") or s == "c" or s.startswith("c "):
            continue
        toks = s.split()
        if len(toks) != 4 or toks[0] not in ("e", "-e"):
            raise IndependentVerificationError(f"{path.name}:{lineno}: bad stream record {s!r}")
        op = "INSERT" if toks[0] == "e" else "DELETE"
        out.append((op, int(toks[1]), int(toks[2]), int(toks[3])))
    return out


def _decode_id_table(id_obj: Any, text_vids: set[int], name: str) -> dict[int, int]:
    """Returns {dense_id: external_id} verifying strict bijection covering text_vids."""
    if isinstance(id_obj, dict) and "forward" in id_obj and "inverse" in id_obj:
        # Legacy v1 format
        fwd = {r["external_id"]: r["dense_id"] for r in id_obj["forward"]}
        inv = {r["dense_id"]: r["external_id"] for r in id_obj["inverse"]}
        if len(fwd) != len(inv) or any(inv[d] != ext for ext, d in fwd.items()):
            raise IndependentVerificationError(f"{name}: forward/inverse mismatch")
        if set(inv) != text_vids:
            raise IndependentVerificationError(f"{name}: IDs do not match graph file vertices")
        return inv
    if isinstance(id_obj, dict) and id_obj.get("kind") == "identity":
        count = int(id_obj["count"])
        if text_vids != set(range(count)):
            raise IndependentVerificationError(f"{name}: identity count {count} != text vertices")
        return {i: i for i in range(count)}
    if isinstance(id_obj, dict) and id_obj.get("kind") == "explicit_list":
        ext_list = list(id_obj["external_ids"])
        if len(ext_list) != len(set(ext_list)):
            raise IndependentVerificationError(f"{name}: duplicate external IDs in explicit_list")
        if text_vids != set(range(len(ext_list))):
            raise IndependentVerificationError(f"{name}: text IDs not contiguous 0..N-1")
        return {i: ext_list[i] for i in range(len(ext_list))}
    if isinstance(id_obj, dict) and id_obj.get("kind") == "raw_identity_sparse":
        vids = list(id_obj["vertex_ids"])
        if len(vids) != len(set(vids)) or set(vids) != text_vids:
            raise IndependentVerificationError(f"{name}: raw_identity_sparse vertex_ids != text vertices")
        return {v: v for v in vids}
    raise IndependentVerificationError(f"{name}: unrecognized id mapping representation")


def _decode_label_table(lbl_obj: Any, name: str) -> dict[int, Any]:
    """Returns {code: typed_value} ensuring bijective typed mapping."""
    if isinstance(lbl_obj, dict) and "forward" in lbl_obj and "inverse" in lbl_obj:
        fwd = {_typed(r["value"]): r["code"] for r in lbl_obj["forward"]}
        inv = {r["code"]: r["value"] for r in lbl_obj["inverse"]}
        if len(fwd) != len(inv) or any(fwd[_typed(v)] != c for c, v in inv.items()):
            raise IndependentVerificationError(f"{name}: label forward/inverse mismatch")
        return inv
    if isinstance(lbl_obj, dict) and lbl_obj.get("kind") in ("compact_table", "rf40-label-table"):
        entries = lbl_obj["entries"]  # list of [code, "int"|"str", value]
        inv = {}
        seen_typed = set()
        for code, tag, val in entries:
            if type(code) is not int:
                raise IndependentVerificationError(f"{name}: non-int code")
            tk = _typed(val)
            if tk[0] != tag:
                raise IndependentVerificationError(f"{name}: tag mismatch {tag} vs {val!r}")
            if code in inv or tk in seen_typed:
                raise IndependentVerificationError(f"{name}: duplicate label code/value")
            inv[code] = val
            seen_typed.add(tk)
        return inv
    raise IndependentVerificationError(f"{name}: unrecognized label mapping format")


EXEC_CFG_KEYS = ("max_work", "continue_on_error", "allow_recovery")


def _verify_exec_cfg_and_case_id(src: dict[str, Any], container: dict[str, Any], label: str) -> None:
    if "case_id" not in container:
        raise IndependentVerificationError(f"{label} missing case_id")
    m_cid = container["case_id"]
    if type(m_cid) is not type(src["case_id"]) or m_cid != src["case_id"]:
        raise IndependentVerificationError(
            f"{label} case_id mismatch: bundle={m_cid!r} vs source={src['case_id']!r}"
        )

    raw_extras = container.get("source_extra_fields")
    if raw_extras is None:
        meta_extras: dict[str, Any] = {}
    elif not isinstance(raw_extras, dict):
        raise IndependentVerificationError(f"{label} source_extra_fields must be a JSON object")
    else:
        meta_extras = raw_extras

    src_exec = src["exec_cfg"]
    meta_exec = {kcfg: meta_extras[kcfg] for kcfg in EXEC_CFG_KEYS if kcfg in meta_extras}
    if set(meta_exec) != set(src_exec):
        raise IndependentVerificationError(
            f"{label} execution config keys mismatch: bundle={sorted(meta_exec)} vs source={sorted(src_exec)}"
        )
    for kcfg, vcfg in src_exec.items():
        if type(meta_exec[kcfg]) is not type(vcfg) or meta_exec[kcfg] != vcfg:
            raise IndependentVerificationError(
                f"{label} execution config mismatch on {kcfg}: bundle={meta_exec[kcfg]!r} vs source={vcfg!r}"
            )


def _check_base_data_stream_labels(
    g_verts: dict[int, int],
    g_edges: list[tuple[int, int, int]],
    st_updates: list[tuple[str, int, int, int]],
    base_v_map: dict[int, Any],
    base_e_map: dict[int, Any],
    label: str,
) -> None:
    for d, lc in g_verts.items():
        if lc not in base_v_map:
            raise IndependentVerificationError(f"{label}: data vertex {d} label code {lc} absent from base codec")
    for u, v, lc in g_edges:
        if lc not in base_e_map:
            raise IndependentVerificationError(f"{label}: data edge ({u},{v}) label code {lc} absent from base codec")
    for idx, (_op, u, v, lc) in enumerate(st_updates):
        if lc not in base_e_map:
            raise IndependentVerificationError(f"{label}: stream[{idx}] ({u},{v}) label code {lc} absent from base codec")


def verify_bundle_against_source(
    source_path: Path,
    bundle_dir: Path,
    case_id: str | None = None,
    case_index: int | None = None,
    codec_path: Path | None = None,
    run_m0_parity: bool = False,
) -> dict[str, Any]:
    """Full independent verification of a converted bundle or dataset run manifest against source JSON."""
    schema, raw = load_source_case(source_path, case_id, case_index)
    src = extract_source_semantics(schema, raw)

    # Determine bundle vs dataset manifest mode
    manifest_file = bundle_dir / "manifest.json"
    meta_file = bundle_dir / "metadata.json"

    if manifest_file.exists() and not meta_file.exists():
        # Dataset mode run/manifest bundle (strict RF40-F05 schema + codec integrity checks!)
        man = _parse_json_unique(manifest_file.read_text(encoding="utf-8"))
        if man.get("manifest_schema") != "rf40-dataset-manifest-v1":
            raise IndependentVerificationError(f"Unsupported manifest_schema: {man.get('manifest_schema')!r}")
        if type(man.get("dataset_id")) is not str or not man["dataset_id"]:
            raise IndependentVerificationError("Invalid or missing manifest.dataset_id")
        if type(man.get("codec_version")) is not int or man["codec_version"] < 1:
            raise IndependentVerificationError(f"Invalid manifest.codec_version: {man.get('codec_version')!r}")

        data_path = Path(man["data_graph_path"])
        if not data_path.is_absolute():
            data_path = (bundle_dir / data_path).resolve()
        query_path = Path(man["query_graph_path"])
        if not query_path.is_absolute():
            query_path = (bundle_dir / query_path).resolve()
        stream_path = Path(man["stream_path"])
        if not stream_path.is_absolute():
            stream_path = (bundle_dir / stream_path).resolve()
        c_path = codec_path or Path(man["codec_path"])
        if not c_path.is_absolute():
            c_path = (bundle_dir / c_path).resolve()

        c_bytes = c_path.read_bytes()
        c_actual_sha = _sha256_bytes(c_bytes)
        file_hashes_man = man.get("file_sha256") or {}
        if "codec_json" not in file_hashes_man or c_actual_sha != file_hashes_man["codec_json"]:
            raise IndependentVerificationError("Manifest file_sha256.codec_json missing or mismatch")
        if "codec_sha256" in man and man["codec_sha256"] != c_actual_sha:
            raise IndependentVerificationError("Manifest codec_sha256 mismatch")

        codec_doc = _parse_json_unique(c_bytes.decode("utf-8"))
        if codec_doc.get("codec_schema") != "rf40-codec-v1":
            raise IndependentVerificationError(f"Unsupported codec_schema: {codec_doc.get('codec_schema')!r}")
        if codec_doc.get("dataset_id") != man["dataset_id"]:
            raise IndependentVerificationError("Codec dataset_id disagrees with manifest")
        if type(codec_doc.get("codec_version")) is not int or codec_doc["codec_version"] != man["codec_version"]:
            raise IndependentVerificationError("Codec version disagrees with manifest")

        if man.get("dataset_layout_path") is not None:
            lpath = Path(man["dataset_layout_path"])
            if not lpath.is_absolute():
                lpath = (bundle_dir / lpath).resolve()
            l_bytes = lpath.read_bytes()
            if "dataset_layout" not in file_hashes_man or _sha256_bytes(l_bytes) != file_hashes_man["dataset_layout"]:
                raise IndependentVerificationError("Manifest file_sha256.dataset_layout missing or mismatch")

        if type(man.get("k")) is not int:
            raise IndependentVerificationError(f"Manifest k must be exact integer, got {man.get('k')!r}")
        k_val = man["k"]
        g_verts, g_edges = parse_rapidflow_graph_file(data_path)
        q_verts, q_edges = parse_rapidflow_graph_file(query_path)
        st_updates = parse_rapidflow_stream_file(stream_path)

        # Verify file hashes recorded in manifest
        if _sha256_bytes(data_path.read_bytes()) != file_hashes_man.get("data_graph"):
            raise IndependentVerificationError("Manifest data_graph SHA-256 mismatch")
        if _sha256_bytes(query_path.read_bytes()) != file_hashes_man.get("query_graph"):
            raise IndependentVerificationError("Manifest query_graph SHA-256 mismatch")
        if _sha256_bytes(stream_path.read_bytes()) != file_hashes_man.get("stream_update"):
            raise IndependentVerificationError("Manifest stream_update SHA-256 mismatch")

        # Verify execution config & case_id parity against source JSON (bidirectional)
        _verify_exec_cfg_and_case_id(src, man, "Manifest")

        g_id_map = _decode_id_table(codec_doc["data_vertex_mapping"], set(g_verts), "codec.data_vertices")
        q_id_map = _decode_id_table(man["query_vertex_mapping"], set(q_verts), "manifest.query_vertices")
        v_lbl_map = _decode_label_table(codec_doc["vertex_label_mapping"], "codec.vlabels")
        e_lbl_map = _decode_label_table(codec_doc["edge_label_mapping"], "codec.elabels")
        _check_base_data_stream_labels(g_verts, g_edges, st_updates, v_lbl_map, e_lbl_map, "Dataset manifest")
        # Merge any query-local extensions (MUST NOT collide with dataset codes!)
        for scope_name, base_map in (("vertex", v_lbl_map), ("edge", e_lbl_map)):
            ext_tbl = (man.get("query_label_extensions") or {}).get(scope_name)
            if ext_tbl:
                ext_dec = _decode_label_table(ext_tbl, f"query_ext.{scope_name}")
                used_vals = {_typed(v) for v in base_map.values()}
                for code, val in ext_dec.items():
                    if code in base_map:
                        raise IndependentVerificationError(f"Query extension code {code} collides with codec!")
                    if _typed(val) in used_vals:
                        raise IndependentVerificationError(f"Query extension label {val!r} already in base codec!")
                    base_map[code] = val

        # Check query edge canonical order if specified
        expected_q_canon = sorted(src["q_vertices"].keys())
        decoded_q_order = [q_id_map[d] for d in sorted(q_verts.keys())]
        if decoded_q_order != expected_q_canon:
            raise IndependentVerificationError(f"Query dense vertex order {decoded_q_order} != sorted external {expected_q_canon}")

    else:
        # Lossless mode (v1 or v2 metadata)
        if not meta_file.exists():
            raise IndependentVerificationError("Incomplete bundle: missing metadata.json")
        meta = _parse_json_unique(meta_file.read_text(encoding="utf-8"))
        data_path = bundle_dir / "data.graph"
        query_path = bundle_dir / "query.graph"
        stream_path = bundle_dir / "stream.update"

        for fn, p in (("data.graph", data_path), ("query.graph", query_path), ("stream.update", stream_path)):
            if not p.exists():
                raise IndependentVerificationError(f"Incomplete bundle: missing {fn}")
            if _sha256_bytes(p.read_bytes()) != meta["output_sha256"][fn]:
                raise IndependentVerificationError(f"Bundle hash mismatch on {fn}")

        g_verts, g_edges = parse_rapidflow_graph_file(data_path)
        q_verts, q_edges = parse_rapidflow_graph_file(query_path)
        st_updates = parse_rapidflow_stream_file(stream_path)
        if type(meta.get("k")) is not int:
            raise IndependentVerificationError(f"Metadata k must be exact integer, got {meta.get('k')!r}")
        k_val = meta["k"]

        _verify_exec_cfg_and_case_id(src, meta, "Metadata")

        mver = meta["metadata_version"]
        if mver == "if2-step2.2-v1":
            g_id_map = _decode_id_table(meta["id_mapping"]["G"], set(g_verts), "v1.id.G")
            q_id_map = _decode_id_table(meta["id_mapping"]["Q"], set(q_verts), "v1.id.Q")
            v_lbl_map = _decode_label_table(meta["label_mapping"]["vertex"], "v1.lbl.v")
            e_lbl_map = _decode_label_table(meta["label_mapping"]["edge"], "v1.lbl.e")
        elif mver == "rf40-meta-v2":
            g_id_map = _decode_id_table(meta["id_mapping"]["G"], set(g_verts), "v2.id.G")
            q_id_map = _decode_id_table(meta["id_mapping"]["Q"], set(q_verts), "v2.id.Q")
            v_lbl_map = _decode_label_table(meta["label_mapping"]["vertex"], "v2.lbl.v")
            e_lbl_map = _decode_label_table(meta["label_mapping"]["edge"], "v2.lbl.e")
            _check_base_data_stream_labels(g_verts, g_edges, st_updates, v_lbl_map, e_lbl_map, "v2 metadata")
            # Merge query-only extensions if stored under v2 dataset-aware lossless
            for scope_name, base_map in (("vertex", v_lbl_map), ("edge", e_lbl_map)):
                ext_tbl = (meta.get("query_label_extensions") or {}).get(scope_name)
                if ext_tbl:
                    ext_dec = _decode_label_table(ext_tbl, f"v2.qext.{scope_name}")
                    used_vals = {_typed(v) for v in base_map.values()}
                    for code, val in ext_dec.items():
                        if code in base_map or _typed(val) in used_vals:
                            raise IndependentVerificationError(f"Query extension collision {code}/{val!r}")
                        base_map[code] = val
        else:
            raise IndependentVerificationError(f"Unsupported metadata version: {mver!r}")

    # 1. Compare k
    if k_val != src["k"]:
        raise IndependentVerificationError(f"Threshold k mismatch: bundle={k_val} vs source={src['k']}")

    def _lbl(tbl: dict[int, Any], code: int, what: str):
        if code not in tbl:
            raise IndependentVerificationError(f"Unknown {what} label code {code}")
        return _typed(tbl[code])

    def _vid(tbl: dict[int, int], d: int, what: str) -> int:
        if d not in tbl:
            raise IndependentVerificationError(f"Unknown {what} dense vertex ID {d}")
        return tbl[d]

    # 2. Independently decode Q vertices & edges
    dec_q_v = {_vid(q_id_map, d, "Q"): _lbl(v_lbl_map, lc, "Q.vertex") for d, lc in q_verts.items()}
    src_q_v = {vid: _typed(lbl) for vid, lbl in src["q_vertices"].items()}
    if dec_q_v != src_q_v:
        raise IndependentVerificationError("Decoded Q vertices/labels differ from source")

    dec_q_e = {(min(_vid(q_id_map, u, "Q"), _vid(q_id_map, v, "Q")), max(_vid(q_id_map, u, "Q"), _vid(q_id_map, v, "Q"))): _lbl(e_lbl_map, lc, "Q.edge") for u, v, lc in q_edges}
    src_q_e = {(min(u, v), max(u, v)): _typed(lbl) for u, v, lbl in src["q_edges"]}
    if dec_q_e != src_q_e:
        raise IndependentVerificationError("Decoded Q edges/labels differ from source")

    # 2b. Verify query canonical edge order matches sorted((rank[lo], rank[hi]))
    src_q_sorted_edges = sorted(
        (min(u, v), max(u, v)) for u, v, _ in src["q_edges"]
    )
    dec_q_edge_seq = [(min(_vid(q_id_map, u, "Q"), _vid(q_id_map, v, "Q")), max(_vid(q_id_map, u, "Q"), _vid(q_id_map, v, "Q"))) for u, v, _ in q_edges]
    if dec_q_edge_seq != src_q_sorted_edges:
        raise IndependentVerificationError(f"Query edge order mismatch: file={dec_q_edge_seq} vs canonical={src_q_sorted_edges}")

    # 3. Independently decode G0 vertices & edges
    dec_g_v = {_vid(g_id_map, d, "G"): _lbl(v_lbl_map, lc, "G.vertex") for d, lc in g_verts.items()}
    src_g_v = {vid: _typed(lbl) for vid, lbl in src["g_vertices"].items()}
    if dec_g_v != src_g_v:
        raise IndependentVerificationError("Decoded G vertices/labels differ from source")

    dec_g_e = {(min(_vid(g_id_map, u, "G"), _vid(g_id_map, v, "G")), max(_vid(g_id_map, u, "G"), _vid(g_id_map, v, "G"))): _lbl(e_lbl_map, lc, "G.edge") for u, v, lc in g_edges}
    src_g_e = {(min(u, v), max(u, v)): _typed(lbl) for u, v, lbl in src["g_edges"]}
    if dec_g_e != src_g_e:
        raise IndependentVerificationError("Decoded G edges/labels differ from source")

    # 4. Independently trace dynamic stream evolution G0 -> G1 -> ... -> Gt
    if len(st_updates) != len(src["updates"]):
        raise IndependentVerificationError(f"Update count mismatch: bundle={len(st_updates)} vs source={len(src['updates'])}")

    src_state = dict(src_g_e)
    dec_state = dict(dec_g_e)
    for step_idx, ((s_op, su, sv, slbl), (d_op, du, dv, dlbl)) in enumerate(zip(src["updates"], st_updates)):
        if s_op != d_op:
            raise IndependentVerificationError(f"Step {step_idx}: op mismatch {d_op} != {s_op}")
        ext_u, ext_v = _vid(g_id_map, du, "stream"), _vid(g_id_map, dv, "stream")
        if (min(ext_u, ext_v), max(ext_u, ext_v)) != (min(su, sv), max(su, sv)):
            raise IndependentVerificationError(f"Step {step_idx}: edge mismatch ({ext_u},{ext_v}) != ({su},{sv})")
        d_typed = _lbl(e_lbl_map, dlbl, f"stream[{step_idx}]")
        s_typed = _typed(slbl)
        if d_typed != s_typed:
            raise IndependentVerificationError(f"Step {step_idx}: label mismatch {d_typed} != {s_typed}")

        key = (min(su, sv), max(su, sv))
        if s_op == "INSERT":
            if key in dec_state:
                raise IndependentVerificationError(f"Step {step_idx}: duplicate insert on decoded state")
            dec_state[key] = d_typed
            src_state[key] = s_typed
        else:
            if key not in dec_state or dec_state[key] != d_typed:
                raise IndependentVerificationError(f"Step {step_idx}: invalid delete on decoded state")
            del dec_state[key]
            del src_state[key]
        if dec_state != src_state:
            raise IndependentVerificationError(f"Step {step_idx}: dynamic state G_{step_idx+1} divergence")

    m0_parity = "NOT_RUN"
    if run_m0_parity:
        sys.path.insert(0, str(REPO_ROOT))
        from scripts.dstar_oracle import DStarDynamicOracle, DStarGraph, DStarUpdate

        def build_oracle_graph(vmap, emap_iter):
            dg = DStarGraph()
            for vid, (_tag, val) in vmap.items():
                dg.add_vertex(vid, val)
            for u, v, (_etag, eval_) in emap_iter:
                dg.add_edge(u, v, eval_)
            return dg

        Q_src = build_oracle_graph(src_q_v, ((u, v, lbl) for (u, v), lbl in src_q_e.items()))
        G_src = build_oracle_graph(src_g_v, ((u, v, lbl) for (u, v), lbl in src_g_e.items()))
        Q_dec = build_oracle_graph(dec_q_v, ((u, v, lbl) for (u, v), lbl in dec_q_e.items()))
        G_dec = build_oracle_graph(dec_g_v, ((u, v, lbl) for (u, v), lbl in dec_g_e.items()))

        vcap = max(32, len(src_g_v))
        qcap = max(12, len(src_q_v))
        o_src = DStarDynamicOracle(Q_src, G_src, src["k"], max_data_vertices=vcap, max_query_vertices=qcap, max_candidates=200000)
        o_dec = DStarDynamicOracle(Q_dec, G_dec, k_val, max_data_vertices=vcap, max_query_vertices=qcap, max_candidates=200000)

        for step_idx, ((s_op, su, sv, slbl), (d_op, du, dv, dlbl)) in enumerate(zip(src["updates"], st_updates)):
            res_s = o_src.apply_update(DStarUpdate(s_op, su, sv, slbl))
            res_d = o_dec.apply_update(DStarUpdate(d_op, g_id_map[du], g_id_map[dv], e_lbl_map[dlbl]))
            if res_s.entered != res_d.entered or res_s.exited != res_d.exited:
                raise IndependentVerificationError(f"M0 tuple parity mismatch at step {step_idx}!")
        m0_parity = "PASS"

    return {
        "status": "PASS",
        "integrity_status": "PASS",
        "semantic_status": "PASS",
        "execution_config_status": "PASS",
        "case_id": src["case_id"],
        "schema": schema,
        "k": k_val,
        "vertices_verified": len(dec_g_v),
        "edges_verified": len(dec_g_e),
        "updates_verified": len(st_updates),
        "m0_parity": m0_parity,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", required=True, type=Path)
    ap.add_argument("--bundle-dir", required=True, type=Path)
    ap.add_argument("--case-id")
    ap.add_argument("--case-index", type=int)
    ap.add_argument("--codec", type=Path)
    ap.add_argument("--m0-parity", action="store_true")
    args = ap.parse_args()
    try:
        res = verify_bundle_against_source(
            args.source, args.bundle_dir, args.case_id, args.case_index, args.codec, args.m0_parity
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except (IndependentVerificationError, OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"Independent verification FAILED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
