#!/usr/bin/env python3
"""
RapidFlow-APX Graph-JSON Converter (Issue #40 Hardened v2).

Supports three subcommands:
1. `json-to-graph`:
   - Default `--mode lossless` (`rf40-meta-v2` compact lossless metadata + dense RapidFlow text)
   - `--mode dataset` (reusable dataset-level `data.graph`, `streams/*.update`, `codec.json`,
     independent `queries/*/query.graph`, query-local label extensions, `runs/*/manifest.json`)
   - `--codec <path>`, `--extend-codec`, `--preserve-numeric-codes`, `--native-strict`
   - Pre-admission bounds (`--max-input-bytes`, `--max-vertices`, `--max-edges`, `--max-updates`,
     `--max-query-vertices`) & streaming JSONL case selection
2. `graph-to-json`:
   - Restores compact `rf40-meta-v2` lossless bundles
   - Preserves strict backward compatibility with legacy `if2-step2.2-v1` bundles
   - Restores `rf40-dataset-manifest-v1` dataset run bundles (via `--input-dir <run_dir>`)
   - Converts plain unannotated `.graph`/`.update` bundles to APX JSON with `--k`
3. `register-dataset`:
   - Fast validation & `codec.json` + `manifest.json` registration directly on native
     `.graph`/`.update` files without converting through JSON.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

# Ensure sibling helper modules inside scripts/ resolve regardless of caller CWD.
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from converter_codec import (  # noqa: E402
    ConversionError,
    DatasetCodec,
    IdMap,
    INT64_MAX,
    INT64_MIN,
    Label,
    MAX_NATIVE_COUNT,
    UINT32_MAX,
    _check_digest,
    _exact_keys,
    arr,
    canonical_bytes,
    check_capacity,
    decode_id_map,
    decode_label_table,
    fail,
    integer,
    label,
    label_table_to_compact_json,
    obj,
    required,
    sha256_hex,
    typed_key,
)
from converter_dataset import (  # noqa: E402
    decode_compact_graph_layout,
    decode_compact_updates_layout,
    encode_compact_graph_layout,
    encode_compact_updates_layout,
    register_existing_graph_dataset,
    write_dataset_mode,
)
from converter_io import (  # noqa: E402
    ResourceLimits,
    check_disk_headroom,
    iter_bounded_lines,
    load_json_strict,
    pre_admit_input_file,
    publish_staged_bundle,
    stream_select_jsonl,
    write_bytes_hashed,
    write_lines_hashed,
)

# Keep compatibility alias for external callers inspecting module attributes.
sha256 = sha256_hex
GRAPH_FILES = ("data.graph", "query.graph", "stream.update")


@dataclass(frozen=True, slots=True)
class Vertex:
    id: int
    label: Label
    extra: dict | None = None


@dataclass(frozen=True, slots=True)
class Edge:
    u: int
    v: int
    label: Label
    extra: dict | None = None


@dataclass(frozen=True, slots=True)
class Update:
    operation: str
    u: int
    v: int
    label: Label
    source_token: str
    extra: dict | None = None


@dataclass(slots=True)
class Graph:
    vertices: list[Vertex]
    edges: list[Edge]
    extra: dict | None = None


@dataclass(slots=True)
class Workload:
    schema: str
    case_id: int | str
    k: int
    query: Graph
    data: Graph
    updates: list[Update]
    extra: dict | None = None
    source: dict | None = None
    logical_fingerprints: dict | None = None
    unicode_escape_detected: bool = False


def extras_or_none(value: dict, keys: tuple[str, ...]) -> dict | None:
    res = {key: item for key, item in value.items() if key not in keys}
    return res or None


def detect_format(document: Any) -> str:
    value = obj(document, "input")
    if "cases" in value:
        return "apx_manifest"
    if any(key in value for key in ("query_edges", "query_vlabels", "query_elabels", "data_vlabels", "G_before", "update")):
        return "dstar02"
    if "stream" in value or "sha256_workload" in value:
        return "dstar03"
    if "updates" in value:
        return "apx"
    fail("Unrecognized JSON schema (expected DSTAR-02, DSTAR-03, APX JSON or APX manifest)")
    return ""


def _case_id(value: Any) -> int | str:
    if type(value) is not int and (type(value) is not str or not value):
        fail("case_id / workload_id / case must be a non-empty string or integer")
    return value


def _read_graph(
    raw: Any,
    schema: str,
    context: str,
    max_v: int,
    max_e: int,
) -> Graph:
    raw = obj(raw, context)
    required(raw, ("vertices", "edges"), context)
    vertices: list[Vertex] = []
    if schema == "dstar03":
        verts_obj = obj(raw["vertices"], f"{context}.vertices")
        if len(verts_obj) > max_v:
            fail(f"{context}: vertex count {len(verts_obj)} exceeds limit {max_v}")
        for raw_id, raw_label in verts_obj.items():
            if not re.fullmatch(r"[+-]?[0-9]+", raw_id) or str(int(raw_id)) != raw_id:
                fail(f"{context}.vertices: vertex key {raw_id!r} must be a canonical integer string")
            vertices.append(Vertex(int(raw_id), label(raw_label, f"{context}.label"), None))
        edges_raw = arr(raw["edges"], f"{context}.edges")
        if len(edges_raw) > max_e:
            fail(f"{context}: edge count {len(edges_raw)} exceeds limit {max_e}")
        edges = []
        for item in edges_raw:
            triple = arr(item, f"{context}.edge")
            if len(triple) != 3:
                fail(f"{context}.edge must be [u, v, label]")
            edges.append(
                Edge(
                    integer(triple[0], f"{context}.edge.u"),
                    integer(triple[1], f"{context}.edge.v"),
                    label(triple[2], f"{context}.edge.label"),
                    None,
                )
            )
    else:
        verts_arr = arr(raw["vertices"], f"{context}.vertices")
        if len(verts_arr) > max_v:
            fail(f"{context}: vertex count {len(verts_arr)} exceeds limit {max_v}")
        for item in verts_arr:
            item = obj(item, f"{context}.vertex")
            required(item, ("id", "label"), f"{context}.vertex")
            vertices.append(
                Vertex(
                    integer(item["id"], f"{context}.vertex.id"),
                    label(item["label"], f"{context}.vertex.label"),
                    extras_or_none(item, ("id", "label")),
                )
            )
        edges_raw = arr(raw["edges"], f"{context}.edges")
        if len(edges_raw) > max_e:
            fail(f"{context}: edge count {len(edges_raw)} exceeds limit {max_e}")
        edges = []
        for item in edges_raw:
            item = obj(item, f"{context}.edge")
            required(item, ("u", "v", "label"), f"{context}.edge")
            edges.append(
                Edge(
                    integer(item["u"], f"{context}.edge.u"),
                    integer(item["v"], f"{context}.edge.v"),
                    label(item["label"], f"{context}.edge.label"),
                    extras_or_none(item, ("u", "v", "label")),
                )
            )
    return Graph(vertices, edges, extras_or_none(raw, ("vertices", "edges")))


def read_dstar02(raw: dict, limits: ResourceLimits = ResourceLimits()) -> Workload:
    raw = obj(raw, "DSTAR-02 case")
    required(raw, ("config", "query_edges", "query_vlabels", "query_elabels",
                   "data_vlabels", "G_before", "update"), "DSTAR-02 case")
    config = raw["config"]
    if type(config) is not str:
        fail("DSTAR-02 config must be a string")
    matches = re.findall(r"(?<!\w)k\s*=\s*([+-]?[0-9]+)(?=\s|[(),;]|$)", config)
    if len(matches) != 1:
        fail("DSTAR-02 config must declare exactly one integer threshold k=...")

    qv_raw = arr(raw["query_vlabels"], "query_vlabels")
    if len(qv_raw) > limits.max_query_vertices:
        fail(f"query vertex count {len(qv_raw)} exceeds max_query_vertices={limits.max_query_vertices}")
    qvertices = [Vertex(i, label(v, "query_vlabels")) for i, v in enumerate(qv_raw)]

    qedges_raw = arr(raw["query_edges"], "query_edges")
    qelabels_raw = arr(raw["query_elabels"], "query_elabels")
    if len(qedges_raw) != len(qelabels_raw):
        fail("query_edges length does not match query_elabels length")
    if len(qedges_raw) > limits.max_edges:
        fail(f"query edge count {len(qedges_raw)} exceeds max_edges={limits.max_edges}")
    qedges = []
    for pair, lbl in zip(qedges_raw, qelabels_raw):
        endpoints = arr(pair, "query_edges.item")
        if len(endpoints) != 2:
            fail("query_edges entry must contain two vertex IDs")
        qedges.append(Edge(integer(endpoints[0], "query u"), integer(endpoints[1], "query v"),
                           label(lbl, "query edge label")))

    dv_raw = arr(raw["data_vlabels"], "data_vlabels")
    if len(dv_raw) > limits.max_vertices:
        fail(f"data vertex count {len(dv_raw)} exceeds max_vertices={limits.max_vertices}")
    g_raw = arr(raw["G_before"], "G_before")
    if len(g_raw) > limits.max_edges:
        fail(f"data edge count {len(g_raw)} exceeds max_edges={limits.max_edges}")

    data = Graph(
        [Vertex(i, label(v, "data_vlabels")) for i, v in enumerate(dv_raw)],
        [],
    )
    for item in g_raw:
        triple = arr(item, "G_before.item")
        if len(triple) != 3:
            fail("G_before entry must be [u, v, label]")
        data.edges.append(Edge(integer(triple[0], "G_before.u"),
                               integer(triple[1], "G_before.v"),
                               label(triple[2], "G_before.label")))

    if limits.max_updates < 1:
        fail(f"update count 1 exceeds max_updates={limits.max_updates}")
    item = obj(raw["update"], "update")
    required(item, ("kind", "edge", "label"), "update")
    token = item["kind"]
    if type(token) is not str or token not in ("INS", "DEL"):
        fail("update.kind must be INS or DEL")
    endpoints = arr(item["edge"], "update.edge")
    if len(endpoints) != 2:
        fail("update.edge must contain two IDs")
    update = Update(
        "INSERT" if token == "INS" else "DELETE",
        integer(endpoints[0], "update.u"),
        integer(endpoints[1], "update.v"),
        label(item["label"], "update.label"),
        token,
        extras_or_none(item, ("kind", "edge", "label")),
    )
    saved = extras_or_none(raw, ("query_edges", "query_vlabels", "query_elabels",
                                 "data_vlabels", "G_before", "update"))
    return Workload("dstar02", _case_id(raw.get("case", "case")), int(matches[0]),
                    Graph(qvertices, qedges), data, [update], saved)


def _verify_dstar03_fingerprints(raw: dict) -> dict:
    result = {
        "algorithm": "sha256",
        "canonicalization": "UTF-8 json.dumps(sort_keys=True,separators=(',',':'),ensure_ascii=False)",
        "verified": {},
    }
    for name, component in (("sha256_query", "query"), ("sha256_initial_graph", "initial_graph"),
                            ("sha256_stream", "stream"), ("sha256_workload", None)):
        if name not in raw:
            continue
        declared = raw[name]
        if type(declared) is not str or not re.fullmatch(r"[0-9a-f]{64}", declared):
            fail(f"{name}: expected a lowercase SHA-256 hex digest")
        content = {k: v for k, v in raw.items() if k != name} if component is None else raw[component]
        actual = sha256_hex(canonical_bytes(content))
        if declared != actual:
            fail(f"{name}: logical fingerprint mismatch")
        result["verified"][name] = actual
    result["workload_excluded_field"] = "sha256_workload"
    return result


def read_dstar03(raw: dict, limits: ResourceLimits = ResourceLimits()) -> Workload:
    raw = obj(raw, "DSTAR-03")
    required(raw, ("initial_graph", "query", "stream", "k"), "DSTAR-03")
    query = _read_graph(raw["query"], "dstar03", "query", limits.max_query_vertices, limits.max_edges)
    data = _read_graph(raw["initial_graph"], "dstar03", "initial_graph", limits.max_vertices, limits.max_edges)
    stream_arr = arr(raw["stream"], "stream")
    if len(stream_arr) > limits.max_updates:
        fail(f"stream update count {len(stream_arr)} exceeds max_updates={limits.max_updates}")
    updates: list[Update] = []
    for index, item in enumerate(stream_arr):
        item = obj(item, f"stream[{index}]")
        required(item, ("operation", "edge", "label"), f"stream[{index}]")
        token = item["operation"]
        if type(token) is not str or token not in ("INSERT", "DELETE"):
            fail(f"stream[{index}].operation must be INSERT or DELETE")
        endpoints = arr(item["edge"], "stream.edge")
        if len(endpoints) != 2:
            fail("stream.edge must contain two IDs")
        if "step" in item and integer(item["step"], "stream.step") != index:
            fail(f"stream[{index}].step must equal its array index")
        updates.append(
            Update(
                token,
                integer(endpoints[0], "stream.u"),
                integer(endpoints[1], "stream.v"),
                label(item["label"], "stream.label"),
                token,
                extras_or_none(item, ("operation", "edge", "label")),
            )
        )
    return Workload(
        "dstar03",
        _case_id(raw.get("workload_id", "workload")),
        integer(raw["k"], "k"),
        query,
        data,
        updates,
        extras_or_none(raw, ("query", "initial_graph", "stream", "k")),
        logical_fingerprints=_verify_dstar03_fingerprints(raw),
    )


def read_apx_json(raw: dict, limits: ResourceLimits = ResourceLimits()) -> Workload:
    raw = obj(raw, "APX workload")
    required(raw, ("initial_graph", "query", "updates", "k"), "APX workload")
    query = _read_graph(raw["query"], "apx", "query", limits.max_query_vertices, limits.max_edges)
    data = _read_graph(raw["initial_graph"], "apx", "initial_graph", limits.max_vertices, limits.max_edges)
    aliases = {"+": "INSERT", "INSERT": "INSERT", "INS": "INSERT",
               "-": "DELETE", "DELETE": "DELETE", "DEL": "DELETE"}
    upd_arr = arr(raw["updates"], "updates")
    if len(upd_arr) > limits.max_updates:
        fail(f"updates count {len(upd_arr)} exceeds max_updates={limits.max_updates}")
    updates: list[Update] = []
    for index, item in enumerate(upd_arr):
        item = obj(item, f"updates[{index}]")
        required(item, ("op", "u", "v", "label"), f"updates[{index}]")
        token = item["op"]
        if type(token) is not str or token not in aliases:
            fail(f"updates[{index}].op: unsupported operation")
        updates.append(
            Update(
                aliases[token],
                integer(item["u"], "update.u"),
                integer(item["v"], "update.v"),
                label(item["label"], "update.label"),
                token,
                extras_or_none(item, ("op", "u", "v", "label")),
            )
        )
    return Workload(
        "apx",
        _case_id(raw.get("case_id", "workload")),
        integer(raw["k"], "k"),
        query,
        data,
        updates,
        extras_or_none(raw, ("query", "initial_graph", "updates", "k")),
    )


READERS = {"dstar02": read_dstar02, "dstar03": read_dstar03, "apx": read_apx_json}


def _edge_key(u: int, v: int) -> tuple[int, int]:
    return (u, v) if u < v else (v, u)


def _graph_state(graph: Graph, context: str, max_v: int, max_e: int) -> tuple[dict[int, Label], dict]:
    if len(graph.vertices) > max_v:
        fail(f"{context}: vertex count {len(graph.vertices)} exceeds limit {max_v}")
    if len(graph.edges) > max_e:
        fail(f"{context}: edge count {len(graph.edges)} exceeds limit {max_e}")
    check_capacity(len(graph.vertices), len(graph.edges))
    vertices: dict[int, Label] = {}
    for vertex in graph.vertices:
        integer(vertex.id, context + ".id")
        label(vertex.label, context + ".label")
        if vertex.id in vertices:
            fail(f"{context}: duplicate vertex ID {vertex.id}")
        vertices[vertex.id] = vertex.label
    if not vertices:
        fail(f"{context}: vertex universe cannot be empty")
    edges: dict[tuple[int, int], Label] = {}
    for edge in graph.edges:
        integer(edge.u, context + ".edge.u")
        integer(edge.v, context + ".edge.v")
        label(edge.label, context + ".edge.label")
        if edge.u == edge.v:
            fail(f"{context}: self-loop ({edge.u}, {edge.v})")
        if edge.u not in vertices or edge.v not in vertices:
            fail(f"{context}: undeclared edge endpoint")
        key = _edge_key(edge.u, edge.v)
        if key in edges:
            fail(f"{context}: duplicate undirected edge {key}")
        edges[key] = edge.label
    return vertices, edges


def edge_connectivity_pairs(sorted_nodes: list[int], edge_pairs: list[tuple[int, int]]) -> int:
    """Exact deterministic Stoer-Wagner global min-cut on vertex IDs and undirected pairs."""
    nodes = list(sorted_nodes)
    if len(nodes) < 2:
        return 0
    adjacency: dict[int, dict[int, int]] = {u: {} for u in nodes}
    for u, v in edge_pairs:
        adjacency[u][v] = 1
        adjacency[v][u] = 1
    answer = len(edge_pairs)
    while len(nodes) > 1:
        used: set[int] = set()
        weights = {u: 0 for u in nodes}
        previous = nodes[0]
        for phase in range(len(nodes)):
            chosen = max((u for u in nodes if u not in used), key=lambda u: (weights[u], -u))
            if phase == len(nodes) - 1:
                answer = min(answer, weights[chosen])
                if answer == 0:
                    return 0
                for neighbor, weight in list(adjacency[chosen].items()):
                    if neighbor == previous:
                        continue
                    adjacency[previous][neighbor] = adjacency[previous].get(neighbor, 0) + weight
                    adjacency[neighbor][previous] = adjacency[previous][neighbor]
                    adjacency[neighbor].pop(chosen, None)
                adjacency[previous].pop(chosen, None)
                del adjacency[chosen]
                nodes.remove(chosen)
            else:
                used.add(chosen)
                for neighbor, weight in adjacency[chosen].items():
                    if neighbor not in used:
                        weights[neighbor] += weight
                previous = chosen
    return answer


def edge_connectivity(graph: Graph) -> int:
    return edge_connectivity_pairs(
        sorted(v.id for v in graph.vertices),
        [(e.u, e.v) for e in graph.edges],
    )


def validate_workload(workload: Workload, limits: ResourceLimits = ResourceLimits()) -> dict[str, int]:
    qvertices, _ = _graph_state(workload.query, "query", limits.max_query_vertices, limits.max_edges)
    vertices, state = _graph_state(workload.data, "initial_graph", limits.max_vertices, limits.max_edges)
    if len(qvertices) < 2:
        fail("query must have at least two vertices")
    k = integer(workload.k, "k")
    lam = edge_connectivity(workload.query)
    if lam == 0:
        fail("query must be connected")
    if not 0 <= k < lam:
        fail(f"D-R threshold rejected: require 0 <= k < lambda(Q)={lam}, got k={k}")
    if workload.extra and "lambda_val" in workload.extra:
        if integer(workload.extra["lambda_val"], "lambda_val") != lam:
            fail("lambda_val does not match computed query edge connectivity")
    if workload.schema == "dstar02":
        config = (workload.extra or {}).get("config", "")
        if re.search(r"(?<!\w)(?:lambda|\u03bb)\s*=", config):
            declared = re.findall(
                r"(?<!\w)(?:lambda|\u03bb)\s*=\s*([+-]?[0-9]+)(?=\s|[(),;]|$)", config
            )
            if len(declared) != 1:
                fail("DSTAR-02 config: expected exactly one integer declared lambda")
            if int(declared[0]) != lam:
                fail(
                    f"DSTAR-02 config declared lambda={declared[0]} does not match "
                    f"computed lambda(Q)={lam}; source config is not modified"
                )
    if len(workload.updates) > limits.max_updates:
        fail(f"update count {len(workload.updates)} exceeds limit {limits.max_updates}")
    peak_edges = len(state)
    for index, update in enumerate(workload.updates):
        prefix = f"update[{index}]"
        integer(update.u, prefix + ".u")
        integer(update.v, prefix + ".v")
        label(update.label, prefix + ".label")
        if update.u not in vertices or update.v not in vertices:
            fail(prefix + ": endpoint outside the fixed data vertex universe")
        if update.u == update.v:
            fail(prefix + ": self-loop")
        key = _edge_key(update.u, update.v)
        if update.operation == "INSERT":
            if key in state:
                fail(prefix + ": insertion of an existing edge")
            state[key] = update.label
        elif update.operation == "DELETE":
            if key not in state:
                fail(prefix + ": deletion of a nonexistent edge")
            if typed_key(state[key]) != typed_key(update.label):
                fail(prefix + ": deletion label mismatch")
            del state[key]
        else:
            fail(prefix + ": unsupported operation")
        check_capacity(len(vertices), len(state))
        if len(state) > limits.max_edges:
            fail(f"{prefix}: peak edge count {len(state)} exceeds limit {limits.max_edges}")
        peak_edges = max(peak_edges, len(state))

    # Verify non-empty extras serialize to strict UTF-8 JSON without creating huge temporary lists.
    try:
        if workload.extra:
            canonical_bytes(workload.extra)
        if workload.query.extra:
            canonical_bytes(workload.query.extra)
        if workload.data.extra:
            canonical_bytes(workload.data.extra)
        for u in workload.updates:
            if u.extra:
                canonical_bytes(u.extra)
        for g in (workload.query, workload.data):
            for x in g.vertices:
                if x.extra:
                    canonical_bytes(x.extra)
            for x in g.edges:
                if x.extra:
                    canonical_bytes(x.extra)
    except (ValueError, TypeError, UnicodeError) as exc:
        fail(f"Source extras cannot be preserved as strict UTF-8 JSON: {exc}")
    return {"lambda_q": lam, "updates": len(workload.updates), "peak_data_edges": peak_edges}


def _has_unicode_escape(token: str) -> bool:
    index = 1
    while index < len(token) - 1:
        if token[index] == "\\":
            if token[index + 1] == "u":
                return True
            index += 2
        else:
            index += 1
    return False


def _collect_string_labels(workload: Workload) -> set[str]:
    out: set[str] = set()
    for g in (workload.query, workload.data):
        for v in g.vertices:
            if type(v.label) is str:
                out.add(v.label)
        for e in g.edges:
            if type(e.label) is str:
                out.add(e.label)
    for u in workload.updates:
        if type(u.label) is str:
            out.add(u.label)
    return out


def _detect_unicode_escape_in_text(raw_text: str, string_labels: set[str]) -> bool:
    if not string_labels:
        return False
    for match in re.finditer(r'"(?:[^"\\]|\\.)*"', raw_text):
        token = match.group()
        if _has_unicode_escape(token) and json.loads(token) in string_labels:
            return True
    return False


def _validate_native_execution_config(workload: Workload) -> list[str]:
    """
    Validate native APX execution config matching tests/native/rapidflow_apx_engines/src/harness_runner.cpp
    (lines 638-694) and json_mini.h parse_number (int64_t).
    """
    viols: list[str] = []
    if not (0 <= workload.k <= UINT32_MAX):
        viols.append("K_OUTSIDE_UINT32_RANGE")
    if workload.schema == "apx" and type(workload.case_id) is not str:
        viols.append("CASE_ID_NOT_STRING")
    ex = workload.extra or {}
    if "max_work" in ex:
        mw = ex["max_work"]
        if type(mw) is not int:
            viols.append("MAX_WORK_NOT_INTEGER")
        elif mw <= 0:
            viols.append("MAX_WORK_NON_POSITIVE")
        elif mw > INT64_MAX:
            viols.append("MAX_WORK_EXCEEDS_INT64")
    if "continue_on_error" in ex and type(ex["continue_on_error"]) is not bool:
        viols.append("CONTINUE_ON_ERROR_NOT_BOOL")
    if "allow_recovery" in ex and type(ex["allow_recovery"]) is not bool:
        viols.append("ALLOW_RECOVERY_NOT_BOOL")
    return viols


def compute_compatibility(
    workload: Workload,
    *,
    full_v_map: dict[tuple[str, Label], int] | None = None,
    full_e_map: dict[tuple[str, Label], int] | None = None,
    g_id_map: IdMap | None = None,
    q_id_map: IdMap | None = None,
    validation: dict[str, int] | None = None,
    preserve_numeric_codes: bool = False,
    precheck_only: bool = False,
) -> dict[str, Any]:
    """
    Compute RF-02 text numeric profile + APX native compatibility accurately
    in a single pass over existing mappings without re-parsing written files.
    """
    # Source external integer bounds check (required by APX json_mini stoll)
    int64_ok = INT64_MIN <= workload.k <= INT64_MAX
    if int64_ok:
        for g in (workload.query, workload.data):
            for v in g.vertices:
                if not (INT64_MIN <= v.id <= INT64_MAX):
                    int64_ok = False
                    break
                if type(v.label) is int and not (INT64_MIN <= v.label <= INT64_MAX):
                    int64_ok = False
                    break
            if not int64_ok:
                break
            for e in g.edges:
                if type(e.label) is int and not (INT64_MIN <= e.label <= INT64_MAX):
                    int64_ok = False
                    break
            if not int64_ok:
                break
    if int64_ok:
        for u in workload.updates:
            if type(u.label) is int and not (INT64_MIN <= u.label <= INT64_MAX):
                int64_ok = False
                break

    exec_viols = _validate_native_execution_config(workload)
    exec_valid = len(exec_viols) == 0

    if precheck_only:
        return {
            "apx_native": {
                "source_workload_schema_supported": workload.schema == "apx",
                "external_integers_fit_int64": int64_ok,
                "execution_config_valid": exec_valid,
                "execution_config_violations": exec_viols,
            }
        }

    string_labels = _collect_string_labels(workload)
    violations: list[str] = []

    if preserve_numeric_codes:
        # Check external source IDs & numeric labels against uint32 dense constraints
        for name, graph in (("Q", workload.query), ("G", workload.data)):
            ids = [v.id for v in graph.vertices]
            if any(i < 0 for i in ids):
                violations.append(name + "_NEGATIVE_VERTEX_ID")
            if any(i > UINT32_MAX for i in ids):
                violations.append(name + "_VERTEX_ID_EXCEEDS_UINT32")
            if set(ids) != set(range(len(ids))):
                violations.append(name + "_SPARSE_VERTEX_IDS")
        if full_v_map is not None:
            for code in full_v_map.values():
                if code < 0:
                    violations.append("VERTEX_LABEL_NEGATIVE")
                elif code > UINT32_MAX:
                    violations.append("VERTEX_LABEL_EXCEEDS_UINT32")
        if full_e_map is not None:
            for code in full_e_map.values():
                if code < 0:
                    violations.append("EDGE_LABEL_NEGATIVE")
                elif code > UINT32_MAX:
                    violations.append("EDGE_LABEL_EXCEEDS_UINT32")
    else:
        # Dense encoded text output always emits contiguous 0..N-1 uint32 IDs & dense 0..L-1 codes
        if g_id_map and g_id_map.count > UINT32_MAX:
            violations.append("G_VERTEX_ID_EXCEEDS_UINT32")
        if q_id_map and q_id_map.count > UINT32_MAX:
            violations.append("Q_VERTEX_ID_EXCEEDS_UINT32")
        if full_v_map and any(c > UINT32_MAX or c < 0 for c in full_v_map.values()):
            violations.append("VERTEX_LABEL_EXCEEDS_UINT32")
        if full_e_map and any(c > UINT32_MAX or c < 0 for c in full_e_map.values()):
            violations.append("EDGE_LABEL_EXCEEDS_UINT32")

    escaped = workload.unicode_escape_detected
    rapidflow_profile = {
        "profile": "documented RF-02: dense nonnegative IDs; unsigned uint32 IDs and labels",
        "uint32_min": 0,
        "uint32_max": UINT32_MAX,
        "structural_graph_valid": True,
        "validated": validation is not None,
        "native_profile_compatible": not violations,
        "violations": violations,
        "numeric_values_changed": not preserve_numeric_codes and bool(
            violations or string_labels or (g_id_map and not g_id_map.is_identity) or (q_id_map and not q_id_map.is_identity)
        ),
        "native_runtime_tested": False,
        "limitation": "Static graph/numeric checks verified; native C++ runtime not invoked by converter",
    }
    return {
        "rapidflow_text": rapidflow_profile,
        "apx_native": {
            "source_workload_schema_supported": workload.schema == "apx",
            "external_integers_fit_int64": int64_ok,
            "execution_config_valid": exec_valid,
            "execution_config_violations": exec_viols,
            "matching_label_unicode_escape_detected": escaped,
            "unicode_scan_scope": "selected workload / source line",
            "direct_selected_workload_label_and_numeric_compatible": (
                workload.schema == "apx" and int64_ok and not escaped and exec_valid
            ),
            "p4a_ensure_ascii_label_roundtrip_safe": not any(
                _has_unicode_escape(json.dumps(s, ensure_ascii=True)) for s in string_labels
            ),
            "unicode_limit": (
                "Current APX json_mini.h decodes JSON \\uXXXX and surrogate pairs to UTF-8 "
                "(historical P4a assumed '?'); text conversion always stores original labels in typed codec metadata"
            ),
            "native_runtime_tested": False,
        },
    }


def read_input(
    path: str | Path,
    case_id: str | None = None,
    case_index: int | None = None,
    limits: ResourceLimits = ResourceLimits(),
) -> Workload:
    if case_id is not None and case_index is not None:
        fail("--case-id and --case-index are mutually exclusive")
    path = Path(path).resolve()
    pre_admit_input_file(path, limits)

    if path.suffix.lower() == ".jsonl":
        selected_raw, selection, raw_sha, raw_size, container = stream_select_jsonl(
            path, case_id, case_index, limits
        )
        schema = detect_format(selected_raw)
        if schema != "dstar02":
            fail("JSONL input must contain independent DSTAR-02 cases")
        workload = READERS[schema](selected_raw, limits)
        logical_sha = sha256_hex(canonical_bytes(selected_raw))
        # Check \u escapes on ONLY the single selected physical line if any string labels exist
        string_labels = _collect_string_labels(workload)
        if string_labels:
            phys_line = selection["physical_line_number"]
            with path.open("rb") as fb:
                for idx, raw_line in enumerate(fb, 1):
                    if idx == phys_line:
                        workload.unicode_escape_detected = _detect_unicode_escape_in_text(
                            raw_line.decode("utf-8-sig"), string_labels
                        )
                        break
        del selected_raw
    else:
        raw_bytes = path.read_bytes()
        raw_sha = sha256_hex(raw_bytes)
        raw_size = len(raw_bytes)
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            fail(f"Input must be UTF-8: {exc}")
        del raw_bytes
        document = load_json_strict(text)
        schema = detect_format(document)
        if schema == "apx_manifest":
            cases = arr(document["cases"], "manifest.cases")
            if "total_cases" in document and integer(document["total_cases"], "total_cases") != len(cases):
                fail("Manifest total_cases does not match cases length")
            if case_index is not None:
                if case_index < 0 or case_index >= len(cases):
                    fail(f"--case-index out of range: 0..{len(cases) - 1}")
                selected_raw = obj(cases[case_index], "selected workload")
                selection = {"manifest_case_index": case_index}
            elif case_id is not None:
                matches = [(c, idx) for idx, c in enumerate(cases) if str(obj(c, "case").get("case_id")) == case_id]
                if len(matches) != 1:
                    fail(f"--case-id {case_id!r}: expected one match, found {len(matches)}")
                selected_raw = obj(matches[0][0], "selected workload")
                selection = {"manifest_case_index": matches[0][1]}
            else:
                if len(cases) != 1:
                    fail("Input contains multiple cases; select exactly one with --case-id or --case-index")
                selected_raw = obj(cases[0], "selected workload")
                selection = {"manifest_case_index": 0}
            if detect_format(selected_raw) != "apx":
                fail("Selected manifest case is not an APX workload")
            container = {
                "kind": "apx_manifest",
                "total_cases": len(cases),
                "extra_fields": extras_or_none(document, ("cases",)) or {},
            }
            schema = "apx"
            del document, cases
        else:
            key = {"dstar02": "case", "dstar03": "workload_id", "apx": "case_id"}[schema]
            if case_index is not None:
                if case_index != 0:
                    fail("--case-index out of range: 0..0")
            elif case_id is not None:
                if str(document.get(key)) != case_id:
                    fail(f"--case-id {case_id!r}: expected one match, found 0")
            selected_raw = document
            selection = {"record_index": 0}
            container = {"kind": "single_workload"}
            del document

        workload = READERS[schema](selected_raw, limits)
        logical_sha = sha256_hex(canonical_bytes(selected_raw))
        del selected_raw
        string_labels = _collect_string_labels(workload)
        if string_labels:
            workload.unicode_escape_detected = _detect_unicode_escape_in_text(text, string_labels)
        del text

    workload.source = {
        "path": str(path),
        "input_raw_sha256": raw_sha,
        "input_size_bytes": raw_size,
        "container": container,
        "selection": selection,
        "selected_object_logical_sha256": logical_sha,
        "selected_object_hash_kind": "canonical JSON, not raw file bytes",
    }
    return workload


def _assign_dense_labels(values_iter, preserve_numeric: bool) -> dict[tuple[str, Label], int]:
    unique = sorted({typed_key(v) for v in values_iter})
    check_capacity(len(unique), 0)
    if preserve_numeric and all(t == "int" and 0 <= val <= UINT32_MAX for t, val in unique):
        return {tk: tk[1] for tk in unique}
    return {tk: code for code, tk in enumerate(unique)}


def _encode_workload_v2_mappings(
    workload: Workload,
    *,
    codec_path: Path | None = None,
    preserve_numeric_codes: bool = False,
    limits: ResourceLimits = ResourceLimits(),
) -> tuple[IdMap, IdMap, dict[tuple[str, Label], int], dict[tuple[str, Label], int], dict[str, dict], DatasetCodec | None]:
    q_id_map = IdMap.from_external_ids(v.id for v in workload.query.vertices)
    if codec_path is not None:
        codec = DatasetCodec.from_json_file(codec_path, max_bytes=limits.max_metadata_bytes)
        g_id_map = codec.data_vertex_mapping
        if g_id_map.raw_identity_sparse:
            fail(
                f"Codec {codec_path} uses raw_identity_sparse mapping (registered native sparse graph); "
                "lossless dense encoding cannot reuse raw_identity_sparse without re-encoding"
            )
        for v in workload.data.vertices:
            _ = g_id_map.to_dense(v.id)
        if g_id_map.count != len(workload.data.vertices):
            fail(f"Dataset data vertex count mismatch against codec {codec_path}")
        q_v = {typed_key(v.label) for v in workload.query.vertices}
        q_e = {typed_key(e.label) for e in workload.query.edges}
        for v in workload.data.vertices:
            if typed_key(v.label) not in codec.vertex_labels:
                fail(f"Data vertex label {v.label!r} absent from supplied frozen codec")
        for e in workload.data.edges:
            if typed_key(e.label) not in codec.edge_labels:
                fail(f"Data edge label {e.label!r} absent from supplied frozen codec")
        for u in workload.updates:
            if typed_key(u.label) not in codec.edge_labels:
                fail(f"Stream edge label {u.label!r} absent from supplied frozen codec")
        full_v, full_e, q_ext = codec.resolve_query_labels(q_v, q_e)
        base_v, base_e = codec.vertex_labels, codec.edge_labels
        return g_id_map, q_id_map, base_v, base_e, {"vertex": q_ext["vertex"], "edge": q_ext["edge"], "full_v": full_v, "full_e": full_e}, codec

    g_id_map = IdMap.from_external_ids(v.id for v in workload.data.vertices)
    v_lbls = _assign_dense_labels(
        (v.label for g in (workload.query, workload.data) for v in g.vertices),
        preserve_numeric_codes,
    )
    e_lbls = _assign_dense_labels(
        [e.label for g in (workload.query, workload.data) for e in g.edges]
        + [u.label for u in workload.updates],
        preserve_numeric_codes,
    )
    return g_id_map, q_id_map, v_lbls, e_lbls, {"vertex": {}, "edge": {}, "full_v": v_lbls, "full_e": e_lbls}, None


def write_rapidflow(
    workload: Workload,
    output_dir: str | Path,
    *,
    mode: str = "lossless",
    codec_path: Path | None = None,
    extend_codec: bool = False,
    dataset_id: str | None = None,
    stream_id: str | None = None,
    query_id: str | None = None,
    preserve_numeric_codes: bool = False,
    native_strict: bool = False,
    limits: ResourceLimits = ResourceLimits(),
) -> dict[str, Any]:
    validation = validate_workload(workload, limits)

    if mode == "dataset":
        return write_dataset_mode(
            workload,
            Path(output_dir),
            dataset_id=dataset_id,
            stream_id=stream_id,
            query_id=query_id,
            codec_path=codec_path,
            extend_codec=extend_codec,
            preserve_numeric_codes=preserve_numeric_codes,
            native_strict=native_strict,
            validation=validation,
            compatibility_fn=lambda wl, **kw: compute_compatibility(wl, preserve_numeric_codes=preserve_numeric_codes, **kw),
            limits=limits,
        )

    if mode != "lossless":
        fail(f"Unsupported output mode: {mode!r}")

    output_dir = Path(output_dir).resolve()
    seed = (workload.extra or {}).get("seed")
    identity = f"{workload.schema}_{workload.case_id}"
    if workload.schema == "dstar02" and seed is not None:
        identity += f"_seed{seed}"
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", identity).strip("._")[:80] or "case"
    suffix = sha256_hex(canonical_bytes([workload.schema, workload.case_id, seed]))[:10]
    destination = output_dir / f"{slug}_{suffix}"
    if os.path.lexists(destination):
        fail(f"Output already exists; refusing to overwrite: {destination}")

    check_disk_headroom(output_dir, limits.min_free_disk_bytes, limits)

    g_id_map, q_id_map, base_v, base_e, ext_bundle, used_codec = _encode_workload_v2_mappings(
        workload, codec_path=codec_path, preserve_numeric_codes=preserve_numeric_codes, limits=limits
    )
    full_v = ext_bundle["full_v"]
    full_e = ext_bundle["full_e"]

    compat = compute_compatibility(
        workload,
        full_v_map=full_v,
        full_e_map=full_e,
        g_id_map=g_id_map,
        q_id_map=q_id_map,
        validation=validation,
        preserve_numeric_codes=preserve_numeric_codes,
    )
    if native_strict:
        if not compat["apx_native"]["external_integers_fit_int64"]:
            fail("Native strict mode rejected workload: external integers exceed signed int64 bounds")
        if not compat["apx_native"]["execution_config_valid"]:
            fail(f"Native strict mode rejected execution config: {compat['apx_native']['execution_config_violations']}")
        if preserve_numeric_codes and not compat["rapidflow_text"]["native_profile_compatible"]:
            fail(f"Native strict mode rejected preserved codes: {compat['rapidflow_text']['violations']}")

    # Precompute compact edge order + layout without building duplicate 300k edge dict lists.
    def _build_indexed(graph: Graph, id_map: IdMap):
        indexed = sorted(
            enumerate(graph.edges),
            key=lambda item: _edge_key(id_map.to_dense(item[1].u), id_map.to_dense(item[1].v)),
        )
        dense_dict = {v.id: id_map.to_dense(v.id) for v in graph.vertices}
        layout = encode_compact_graph_layout(graph.vertices, graph.edges, graph.extra, dense_dict, indexed)
        return indexed, layout

    data_indexed, data_layout = _build_indexed(workload.data, g_id_map)
    query_indexed, query_layout = _build_indexed(workload.query, q_id_map)
    updates_layout = encode_compact_updates_layout(workload.updates)

    def _graph_lines(graph: Graph, id_map: IdMap, indexed):
        if id_map.is_identity and len(graph.vertices) > 0:
            # Map vertices by ID for O(N) ordered vertex emit
            ext_to_v = {v.id: v for v in graph.vertices}
            for d in range(id_map.count):
                yield f"v {d} {full_v[typed_key(ext_to_v[d].label)]}\n"
        else:
            ext_to_v = {v.id: v for v in graph.vertices}
            for d in range(id_map.count):
                v = ext_to_v[id_map.to_external(d)]
                yield f"v {d} {full_v[typed_key(v.label)]}\n"
        for _si, edge in indexed:
            du, dv = id_map.to_dense(edge.u), id_map.to_dense(edge.v)
            lo, hi = (du, dv) if du < dv else (dv, du)
            yield f"e {lo} {hi} {full_e[typed_key(edge.label)]}\n"

    def _stream_lines():
        for upd in workload.updates:
            tok = "e" if upd.operation == "INSERT" else "-e"
            yield f"{tok} {g_id_map.to_dense(upd.u)} {g_id_map.to_dense(upd.v)} {full_e[typed_key(upd.label)]}\n"

    hashes: dict[str, str] = {}

    def stage_writer(staging: Path) -> tuple[list[str], str]:
        d_sha, _ = write_lines_hashed(staging / "data.graph", _graph_lines(workload.data, g_id_map, data_indexed))
        q_sha, _ = write_lines_hashed(staging / "query.graph", _graph_lines(workload.query, q_id_map, query_indexed))
        s_sha, _ = write_lines_hashed(staging / "stream.update", _stream_lines())
        hashes["data.graph"] = d_sha
        hashes["query.graph"] = q_sha
        hashes["stream.update"] = s_sha

        metadata: dict[str, Any] = {
            "metadata_version": "rf40-meta-v2",
            "source_schema": workload.schema,
            "case_id": workload.case_id,
            "k": workload.k,
            "source": workload.source,
            "source_extra_fields": workload.extra or {},
            "id_mapping": {
                "G": g_id_map.to_compact_json(),
                "Q": q_id_map.to_compact_json(),
            },
            "label_mapping": {
                "vertex": label_table_to_compact_json(base_v),
                "edge": label_table_to_compact_json(base_e),
            },
            "label_policy": "sort typed (int before str), assign dense codes; no Unicode normalization",
            "query_canonical_order": "sorted_ascending_external_vertex_id",
            "preserve_numeric_codes": preserve_numeric_codes,
            "layout": {
                "initial_graph": data_layout,
                "query": query_layout,
                "updates": updates_layout,
            },
            "validation": validation,
            "dstar03_logical_fingerprints": workload.logical_fingerprints,
            "output_sha256": hashes,
            "metadata_self_hash": "not embedded; emitted by CLI to avoid a circular digest",
            "compatibility": compat,
            "recovery_scope": (
                "selected workload only; graph topology read from text files; "
                "compact rf40-meta-v2 layout"
            ),
        }
        if ext_bundle["vertex"] or ext_bundle["edge"]:
            metadata["query_label_extensions"] = {
                "vertex": label_table_to_compact_json(ext_bundle["vertex"]) if ext_bundle["vertex"] else None,
                "edge": label_table_to_compact_json(ext_bundle["edge"]) if ext_bundle["edge"] else None,
            }
        if used_codec is not None:
            metadata["dataset_codec_sha256"] = used_codec.compute_sha256()

        meta_str = json.dumps(metadata, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
        meta_bytes = meta_str.encode("utf-8")
        if len(meta_bytes) > limits.max_metadata_bytes:
            fail(f"Metadata byte size {len(meta_bytes)} exceeds max_metadata_bytes={limits.max_metadata_bytes}")
        write_bytes_hashed(staging / ".rf40-managed", b'{"schema":"rf40-managed-v1","kind":"lossless_bundle"}\n')
        hashes["metadata.json"] = write_bytes_hashed(staging / "metadata.json", meta_bytes)[0]
        return ["data.graph", "query.graph", "stream.update", ".rf40-managed"], "metadata.json"

    publish_staged_bundle(output_dir, destination, stage_writer)

    return {
        "mode": "lossless",
        "metadata_version": "rf40-meta-v2",
        "case_id": workload.case_id,
        "source_schema": workload.schema,
        "output_directory": str(destination),
        "sha256": dict(hashes),
        "validation": validation,
        "compatibility": compat,
    }


# ---------------------------------------------------------------------------
# Reverse path: supports rf40-meta-v2, legacy if2-step2.2-v1, dataset manifest,
# and plain text conversion with --k.
# ---------------------------------------------------------------------------

def _text_number(token: str, context: str) -> int:
    if not re.fullmatch(r"[+-]?[0-9]+", token):
        fail(f"{context}: expected decimal integer, got {token!r}")
    number = int(token)
    if not INT64_MIN <= number <= INT64_MAX:
        fail(f"{context}: text integer outside APX signed int64 range")
    return number


def _stream_parse_graph_bytes_and_hash(
    path: Path,
    name: str,
    *,
    limits: ResourceLimits = ResourceLimits(),
    max_vertices: int | None = None,
) -> tuple[Graph, str]:
    if not os.path.isfile(path):
        fail(f"Cannot read required file {name}: {path}")
    pre_admit_input_file(path, limits)
    v_cap = max_vertices if max_vertices is not None else limits.max_vertices
    hasher = hashlib.sha256()
    vertices: list[Vertex] = []
    edges: list[Edge] = []
    with path.open("rb") as fb:
        for lineno, raw_line in iter_bounded_lines(fb, limits.max_line_bytes, limits.max_input_bytes):
            hasher.update(raw_line)
            if lineno == 1 and raw_line.startswith(b"\xef\xbb\xbf"):
                raw_line = raw_line[3:]
            try:
                line = raw_line.decode("utf-8")
            except UnicodeDecodeError as exc:
                fail(f"{name}: invalid UTF-8: {exc}")
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped == "c" or stripped.startswith("c "):
                continue
            tokens = stripped.split()
            context = f"{name}:{lineno}"
            if tokens[0] == "v" and len(tokens) == 3:
                if len(vertices) + 1 > v_cap:
                    fail(f"{name}: vertex count exceeds limit {v_cap}")
                vertices.append(Vertex(_text_number(tokens[1], context), _text_number(tokens[2], context)))
            elif tokens[0] == "e" and len(tokens) == 4:
                if len(edges) + 1 > limits.max_edges:
                    fail(f"{name}: edge count exceeds limit {limits.max_edges}")
                edges.append(Edge(
                    _text_number(tokens[1], context),
                    _text_number(tokens[2], context),
                    _text_number(tokens[3], context),
                ))
            else:
                fail(f"{context}: expected 'v ID LABEL' or 'e U V LABEL'")
    return Graph(vertices, edges), hasher.hexdigest()


def _stream_parse_updates_bytes_and_hash(
    path: Path,
    *,
    limits: ResourceLimits = ResourceLimits(),
) -> tuple[list[Update], str]:
    if not os.path.isfile(path):
        fail(f"Cannot read required file stream.update: {path}")
    pre_admit_input_file(path, limits)
    hasher = hashlib.sha256()
    updates: list[Update] = []
    with path.open("rb") as fb:
        for lineno, raw_line in iter_bounded_lines(fb, limits.max_line_bytes, limits.max_input_bytes):
            hasher.update(raw_line)
            if lineno == 1 and raw_line.startswith(b"\xef\xbb\xbf"):
                raw_line = raw_line[3:]
            try:
                line = raw_line.decode("utf-8")
            except UnicodeDecodeError as exc:
                fail(f"stream.update: invalid UTF-8: {exc}")
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped == "c" or stripped.startswith("c "):
                continue
            tokens = stripped.split()
            if len(tokens) != 4 or tokens[0] not in ("e", "-e"):
                fail(f"stream.update:{lineno}: expected 'e U V LABEL' or '-e U V LABEL'")
            if len(updates) + 1 > limits.max_updates:
                fail(f"stream.update: update count exceeds limit {limits.max_updates}")
            ctx = f"stream.update:{lineno}"
            u = _text_number(tokens[1], ctx)
            v = _text_number(tokens[2], ctx)
            lbl = _text_number(tokens[3], ctx)
            updates.append(Update(
                "INSERT" if tokens[0] == "e" else "DELETE",
                u, v, lbl, "+" if tokens[0] == "e" else "-",
            ))
    return updates, hasher.hexdigest()


def _extra_fields(raw: Any, reserved: tuple[str, ...], context: str) -> dict:
    raw = obj(raw, context)
    collision = set(raw).intersection(reserved)
    if collision:
        fail(f"{context}: extra fields collide with core fields: {sorted(collision)}")
    return dict(raw)


def _permutation(raw: Any, expected: set[int], context: str) -> list[int]:
    indices = arr(raw, context)
    for index in indices:
        integer(index, context)
    if len(indices) != len(expected) or set(indices) != expected:
        fail(context + ": expected a complete permutation without duplicates")
    return indices


def _restore_graph_v1(graph: Graph, layout: Any, ids: dict[int, int], labels: dict, schema: str, context: str) -> Graph:
    layout = _exact_keys(layout, ("extra_fields", "vertex_order", "vertex_extra_fields",
                                  "edge_records_in_source_order"), context)
    graph_extra = _extra_fields(layout["extra_fields"], ("vertices", "edges"), context + ".extra_fields")
    if schema == "dstar02" and graph_extra:
        fail(context + ": DSTAR-02 has no graph-object extra fields")
    source_vertices = {v.id: v for v in graph.vertices}
    if len(source_vertices) != len(graph.vertices) or set(source_vertices) != set(ids):
        fail(context + ": ID mapping does not cover the text vertices exactly")
    order = _permutation(layout["vertex_order"], set(source_vertices), context + ".vertex_order")
    vertex_extras = {}
    for record in arr(layout["vertex_extra_fields"], context + ".vertex_extra_fields"):
        record = _exact_keys(record, ("dense_id", "fields"), context + ".vertex_extra_fields.entry")
        dense = integer(record["dense_id"], context + ".dense_id")
        if dense not in source_vertices or dense in vertex_extras:
            fail(context + ": duplicate or unknown vertex extra-fields ID")
        vertex_extras[dense] = _extra_fields(record["fields"], ("id", "label"), context + ".vertex fields")
    if schema != "apx" and vertex_extras:
        fail(context + ": source schema cannot represent per-vertex extra fields")
    vertices = []
    for dense in order:
        vertex = source_vertices[dense]
        if vertex.label not in labels["vertex"]:
            fail(context + ": unknown vertex label code")
        vertices.append(Vertex(ids[dense], labels["vertex"][vertex.label], vertex_extras.get(dense) or None))
    records = arr(layout["edge_records_in_source_order"], context + ".edge_records_in_source_order")
    if len(records) != len(graph.edges):
        fail(context + ": edge layout count does not match text edges")
    indices = []
    edges = []
    for raw in records:
        record = _exact_keys(raw, ("output_index", "reversed", "extra_fields"), context + ".edge layout")
        index = integer(record["output_index"], context + ".output_index")
        if not 0 <= index < len(graph.edges):
            fail(context + ": edge layout index out of range")
        if type(record["reversed"]) is not bool:
            fail(context + ": reversed flag must be boolean")
        indices.append(index)
        extra = _extra_fields(record["extra_fields"], ("u", "v", "label"), context + ".edge extra_fields")
        if schema != "apx" and extra:
            fail(context + ": source schema cannot represent per-edge extra fields")
        edge = graph.edges[index]
        if edge.u not in ids or edge.v not in ids or edge.label not in labels["edge"]:
            fail(context + ": unknown edge endpoint or label code")
        if edge.u >= edge.v:
            fail(context + ": encoded static edge must have u < v")
        u, v = ids[edge.u], ids[edge.v]
        if record["reversed"]:
            u, v = v, u
        edges.append(Edge(u, v, labels["edge"][edge.label], extra or None))
    _permutation(indices, set(range(len(graph.edges))), context + ".edge output indices")
    return Graph(vertices, edges, graph_extra or None)


def _restore_updates_v1(updates: list[Update], layout: Any, ids: dict[int, int], labels: dict, schema: str) -> list[Update]:
    records = arr(layout, "layout.updates")
    if len(records) != len(updates):
        fail("layout.updates: update count does not match stream.update")
    operations = {
        "dstar02": {"INS": "INSERT", "DEL": "DELETE"},
        "dstar03": {"INSERT": "INSERT", "DELETE": "DELETE"},
        "apx": {"+": "INSERT", "-": "DELETE", "INS": "INSERT", "DEL": "DELETE", "INSERT": "INSERT", "DELETE": "DELETE"},
    }
    reserved = {"dstar02": ("kind", "edge", "label"), "dstar03": ("operation", "edge", "label"), "apx": ("op", "u", "v", "label")}
    restored = []
    for index, (update, raw) in enumerate(zip(updates, records)):
        record = _exact_keys(raw, ("source_operation", "extra_fields"), f"layout.updates[{index}]")
        token = record["source_operation"]
        if type(token) is not str or operations[schema].get(token) != update.operation:
            fail(f"layout.updates[{index}]: source operation disagrees with text")
        extra = _extra_fields(record["extra_fields"], reserved[schema], f"layout.updates[{index}].extra_fields")
        if update.u not in ids or update.v not in ids or update.label not in labels["edge"]:
            fail(f"stream.update[{index}]: unknown endpoint or label code")
        restored.append(Update(update.operation, ids[update.u], ids[update.v], labels["edge"][update.label], token, extra or None))
    return restored


def _restore_graph_v2(graph: Graph, layout_raw: Any, ids: dict[int, int], labels: dict, schema: str, context: str) -> Graph:
    source_vertices = {v.id: v for v in graph.vertices}
    if len(source_vertices) != len(graph.vertices) or set(source_vertices) != set(ids):
        fail(context + ": ID mapping does not cover the text vertices exactly")
    graph_extra, v_order, v_extras, e_out_idx, rev_flags, e_extras = decode_compact_graph_layout(
        layout_raw, len(graph.vertices), len(graph.edges), schema, context
    )
    vertices = []
    for dense in v_order:
        vertex = source_vertices[dense]
        if vertex.label not in labels["vertex"]:
            fail(context + ": unknown vertex label code")
        vertices.append(Vertex(ids[dense], labels["vertex"][vertex.label], v_extras.get(dense)))

    edges = []
    for sidx, out_idx in enumerate(e_out_idx):
        edge = graph.edges[out_idx]
        if edge.u not in ids or edge.v not in ids or edge.label not in labels["edge"]:
            fail(context + ": unknown edge endpoint or label code")
        if edge.u >= edge.v:
            fail(context + ": encoded static edge must have u < v")
        u, v = ids[edge.u], ids[edge.v]
        if rev_flags[sidx]:
            u, v = v, u
        edges.append(Edge(u, v, labels["edge"][edge.label], e_extras.get(sidx)))
    return Graph(vertices, edges, graph_extra or None)


def _restore_updates_v2(updates: list[Update], layout_raw: Any, ids: dict[int, int], labels: dict, schema: str) -> list[Update]:
    tokens, u_extras = decode_compact_updates_layout(layout_raw, len(updates), schema)
    operations = {
        "dstar02": {"INS": "INSERT", "DEL": "DELETE"},
        "dstar03": {"INSERT": "INSERT", "DELETE": "DELETE"},
        "apx": {"+": "INSERT", "-": "DELETE", "INS": "INSERT", "DEL": "DELETE", "INSERT": "INSERT", "DELETE": "DELETE"},
    }
    restored: list[Update] = []
    for idx, (upd, tok) in enumerate(zip(updates, tokens)):
        if operations[schema].get(tok) != upd.operation:
            fail(f"layout.updates[{idx}]: source operation {tok!r} disagrees with text {upd.operation!r}")
        if upd.u not in ids or upd.v not in ids or upd.label not in labels["edge"]:
            fail(f"stream.update[{idx}]: unknown endpoint or label code")
        restored.append(Update(upd.operation, ids[upd.u], ids[upd.v], labels["edge"][upd.label], tok, u_extras.get(idx)))
    return restored


def _serialize_source(workload: Workload) -> dict:
    schema = workload.schema
    forbidden = {
        "dstar02": ("query_edges", "query_vlabels", "query_elabels", "data_vlabels", "G_before", "update"),
        "dstar03": ("initial_graph", "query", "stream", "k"),
        "apx": ("initial_graph", "query", "updates", "k"),
    }
    raw = _extra_fields(workload.extra or {}, forbidden[schema], "source_extra_fields")
    if schema == "dstar02":
        for graph in (workload.data, workload.query):
            if [v.id for v in graph.vertices] != list(range(len(graph.vertices))):
                fail("DSTAR-02 recovery requires the original implicit vertex ID order")
        if len(workload.updates) != 1:
            fail("DSTAR-02 recovery requires exactly one independent update")
        raw.update(
            query_vlabels=[v.label for v in workload.query.vertices],
            query_edges=[[e.u, e.v] for e in workload.query.edges],
            query_elabels=[e.label for e in workload.query.edges],
            data_vlabels=[v.label for v in workload.data.vertices],
            G_before=[[e.u, e.v, e.label] for e in workload.data.edges],
        )
        upd = workload.updates[0]
        raw["update"] = {**(upd.extra or {}), "kind": upd.source_token, "edge": [upd.u, upd.v], "label": upd.label}
        return raw

    def graph_value(graph: Graph):
        gex = graph.extra or {}
        if schema == "dstar03":
            vertices = {str(v.id): v.label for v in graph.vertices}
            edges = [[e.u, e.v, e.label] for e in graph.edges]
        else:
            vertices = [{**(v.extra or {}), "id": v.id, "label": v.label} for v in graph.vertices]
            edges = [{**(e.extra or {}), "u": e.u, "v": e.v, "label": e.label} for e in graph.edges]
        return {**gex, "vertices": vertices, "edges": edges}

    raw.update(k=workload.k, query=graph_value(workload.query), initial_graph=graph_value(workload.data))
    if schema == "dstar03":
        raw["stream"] = [
            {**(u.extra or {}), "operation": u.source_token, "edge": [u.u, u.v], "label": u.label}
            for u in workload.updates
        ]
    else:
        raw["updates"] = [
            {**(u.extra or {}), "op": u.source_token, "u": u.u, "v": u.v, "label": u.label}
            for u in workload.updates
        ]
    return raw


def _restore_verified_bundle(
    query: Graph,
    data: Graph,
    updates: list[Update],
    file_hashes: dict[str, str],
    meta: dict,
    supplied_k: int | None,
    allow_unverified_source: bool,
    *,
    is_dataset_manifest: bool = False,
    codec_obj: DatasetCodec | None = None,
    dataset_layout_doc: dict | None = None,
    limits: ResourceLimits = ResourceLimits(),
) -> tuple[dict, dict]:
    schema = meta["source_schema"]
    if type(schema) is not str or schema not in READERS:
        fail("metadata.source_schema: unsupported source schema")
    k = integer(meta["k"], "metadata.k")
    if supplied_k is not None and integer(supplied_k, "--k") != k:
        fail("--k disagrees with metadata.k; metadata is never overridden")

    encoded = Workload("apx", "encoded", k, query, data, updates, None)
    encoded_validation = validate_workload(encoded, limits)
    declared_validation = _exact_keys(meta["validation"], ("lambda_q", "updates", "peak_data_edges"), "metadata.validation")
    for name, actual in encoded_validation.items():
        if integer(declared_validation[name], "metadata.validation." + name) != actual:
            fail(f"metadata.validation.{name} disagrees with text")

    mver = meta.get("metadata_version")
    if is_dataset_manifest:
        assert codec_obj is not None
        g_ids = decode_id_map(codec_obj.data_vertex_mapping.to_compact_json(), "codec.data_vertex_mapping")
        q_ids = decode_id_map(meta["query_vertex_mapping"], "manifest.query_vertex_mapping")
        if set(g_ids) != {v.id for v in data.vertices}:
            fail("Dataset codec data_vertex_mapping dense universe disagrees with data.graph vertices")
        if set(q_ids) != {v.id for v in query.vertices}:
            fail("Dataset manifest query_vertex_mapping dense universe disagrees with query.graph vertices")
        ids = {"G": g_ids, "Q": q_ids}
        v_map = {code: tk[1] for tk, code in codec_obj.vertex_labels.items()}
        e_map = {code: tk[1] for tk, code in codec_obj.edge_labels.items()}
        if not {v.label for v in data.vertices}.issubset(v_map):
            fail("Dataset codec vertex_labels missing codes required by data.graph")
        if not ({e.label for e in data.edges} | {u.label for u in updates}).issubset(e_map):
            fail("Dataset codec edge_labels missing codes required by data.graph or stream.update")
        q_ext = meta.get("query_label_extensions") or {}
        for scope, base_map in (("vertex", v_map), ("edge", e_map)):
            ext_tbl = q_ext.get(scope)
            if ext_tbl is not None:
                ext_dec = decode_label_table(ext_tbl, f"query_label_extensions.{scope}")
                for code, val in ext_dec.items():
                    if code in base_map or typed_key(val) in {typed_key(x) for x in base_map.values()}:
                        fail(f"query_label_extensions.{scope} collides with dataset codec")
                    base_map[code] = val
        labels = {"vertex": v_map, "edge": e_map}
        is_v1 = False
    elif mver == "if2-step2.2-v1":
        id_tables = _exact_keys(meta["id_mapping"], ("G", "Q"), "metadata.id_mapping")
        ids = {name: decode_id_map(id_tables[name], "id_mapping." + name, require_v1_strict=True) for name in ("G", "Q")}
        label_tables = _exact_keys(meta["label_mapping"], ("vertex", "edge"), "metadata.label_mapping")
        labels = {name: decode_label_table(label_tables[name], "label_mapping." + name, require_contiguous=True) for name in ("vertex", "edge")}
        is_v1 = True
    elif mver == "rf40-meta-v2":
        id_tables = _exact_keys(meta["id_mapping"], ("G", "Q"), "metadata.id_mapping")
        ids = {name: decode_id_map(id_tables[name], "id_mapping." + name) for name in ("G", "Q")}
        if set(ids["G"]) != {v.id for v in data.vertices} or set(ids["Q"]) != {v.id for v in query.vertices}:
            fail("metadata.id_mapping dense universe disagrees with graph vertices")
        label_tables = _exact_keys(meta["label_mapping"], ("vertex", "edge"), "metadata.label_mapping")
        labels = {name: decode_label_table(label_tables[name], "label_mapping." + name) for name in ("vertex", "edge")}
        if not {v.label for v in data.vertices}.issubset(labels["vertex"]):
            fail("Base vertex label mapping missing codes required by data.graph")
        if not ({e.label for e in data.edges} | {u.label for u in updates}).issubset(labels["edge"]):
            fail("Base edge label mapping missing codes required by data.graph or stream.update")
        q_ext = meta.get("query_label_extensions") or {}
        for scope, base_map in (("vertex", labels["vertex"]), ("edge", labels["edge"])):
            ext_tbl = q_ext.get(scope)
            if ext_tbl is not None:
                ext_dec = decode_label_table(ext_tbl, f"query_label_extensions.{scope}")
                for code, val in ext_dec.items():
                    if code in base_map or typed_key(val) in {typed_key(x) for x in base_map.values()}:
                        fail(f"query_label_extensions.{scope} code/value collision")
                    base_map[code] = val
        is_v1 = False
    else:
        fail(f"Unsupported metadata version: {mver!r}")
        return {}, {}

    observed_vertex = {v.label for g in (query, data) for v in g.vertices}
    observed_edge = {e.label for g in (query, data) for e in g.edges}
    observed_edge.update(u.label for u in updates)
    if is_v1:
        if observed_vertex != set(labels["vertex"]) or observed_edge != set(labels["edge"]):
            fail("Label mappings must cover exactly all text label codes, with no unused entries")
    else:
        if not observed_vertex.issubset(labels["vertex"]) or not observed_edge.issubset(labels["edge"]):
            fail("Label mappings do not cover all text label codes present in graph/stream files")

    if dataset_layout_doc is not None:
        raw_layout = obj(meta.get("layout", {}), "manifest.layout")
        required(raw_layout, ("query",), "manifest.layout")
        layouts = {
            "initial_graph": dataset_layout_doc["initial_graph"],
            "updates": dataset_layout_doc["updates"],
            "query": raw_layout["query"],
        }
    else:
        layouts = _exact_keys(meta["layout"], ("initial_graph", "query", "updates"), "metadata.layout")
    if is_v1:
        restored_q = _restore_graph_v1(query, layouts["query"], ids["Q"], labels, schema, "layout.query")
        restored_d = _restore_graph_v1(data, layouts["initial_graph"], ids["G"], labels, schema, "layout.initial_graph")
        restored_u = _restore_updates_v1(updates, layouts["updates"], ids["G"], labels, schema)
    else:
        restored_q = _restore_graph_v2(query, layouts["query"], ids["Q"], labels, schema, "layout.query")
        restored_d = _restore_graph_v2(data, layouts["initial_graph"], ids["G"], labels, schema, "layout.initial_graph")
        restored_u = _restore_updates_v2(updates, layouts["updates"], ids["G"], labels, schema)

    source_workload = Workload(
        schema,
        _case_id(meta["case_id"]),
        k,
        restored_q,
        restored_d,
        restored_u,
        obj(meta["source_extra_fields"], "source_extra_fields") or None,
    )
    raw = _serialize_source(source_workload)

    # Verify schema-specific invariants cleanly (DSTAR-02 config k/lambda check, DSTAR-03 fingerprints)
    if schema == "dstar03" and raw.get("sha256_workload") is not None:
        fp = _verify_dstar03_fingerprints(raw)
        if meta.get("dstar03_logical_fingerprints") is not None:
            if canonical_bytes(fp) != canonical_bytes(meta["dstar03_logical_fingerprints"]):
                fail("Restored DSTAR-03 logical fingerprints disagree with metadata")
    elif meta.get("dstar03_logical_fingerprints") is not None:
        fp_declared = meta["dstar03_logical_fingerprints"]
        if schema == "dstar03":
            fp_actual = _verify_dstar03_fingerprints(raw)
            if canonical_bytes(fp_actual) != canonical_bytes(fp_declared):
                fail("Restored DSTAR-03 logical fingerprints disagree with metadata")

    source = obj(meta["source"], "metadata.source")
    digest = sha256_hex(canonical_bytes(raw))
    selected_verified = None
    if "selected_object_logical_sha256" in source:
        expected = _check_digest(source["selected_object_logical_sha256"], "source.selected_object_logical_sha256")
        if digest != expected:
            fail("Restored selected_object_logical_sha256 mismatch")
        selected_verified = True
    elif not allow_unverified_source:
        fail(
            "Missing selected_object_logical_sha256: source restoration needs a logical source digest. "
            "Use --allow-unverified-source only for explicitly unverified recovery"
        )

    # Compute compatibility summary from verified text representation once
    compat = compute_compatibility(
        Workload("apx", "text", k, query, data, updates, None),
        validation=encoded_validation,
        preserve_numeric_codes=bool(meta.get("preserve_numeric_codes", False)),
    )

    return raw, {
        "mode": "source_restoration" if selected_verified else "source_restoration_unverified",
        "source_schema": schema,
        "source_evidence_verified": bool(selected_verified),
        "source_hash_verification_status": (
            "LOGICAL_HASH_MATCH" if selected_verified else "UNVERIFIED_SOURCE_HASH_MISSING"
        ),
        "integrity_limitation": (
            "Unkeyed hashes stored in metadata establish consistency; "
            "they do not authenticate maliciously rewritten metadata"
        ),
        "graph_file_hashes_verified": True,
        "selected_object_logical_sha256_verified": selected_verified,
        "restored_object_logical_sha256": digest,
        "dstar03_logical_fingerprints": meta.get("dstar03_logical_fingerprints"),
        "validation": encoded_validation,
        "native_profile": compat["rapidflow_text"],
        "structural_graph_valid": True,
        "native_runtime_tested": False,
        "input_sha256": file_hashes,
    }


def _validate_manifest_and_codec_strict(
    directory: Path,
    manifest: dict,
    limits: ResourceLimits,
) -> tuple[DatasetCodec, Path, str]:
    """
    Unified schema & digest validation boundary for rf40-dataset-manifest-v1 + rf40-codec-v1 (RF40-F04).
    Runs BEFORE opening or parsing graph/stream text files.
    """
    required(
        manifest,
        ("manifest_schema", "storage_mode", "dataset_id", "codec_version", "codec_path",
         "data_graph_path", "file_sha256"),
        "manifest",
    )
    if manifest["manifest_schema"] != "rf40-dataset-manifest-v1":
        fail(f"Unsupported manifest_schema: {manifest['manifest_schema']!r}")
    storage_mode = manifest["storage_mode"]
    if type(storage_mode) is not str or storage_mode not in ("dataset", "registered_native_dataset"):
        fail(f"Unsupported manifest storage_mode: {storage_mode!r}")
    ds_id = manifest["dataset_id"]
    if type(ds_id) is not str or not ds_id:
        fail("manifest.dataset_id must be a non-empty string")
    m_cver = integer(manifest["codec_version"], "manifest.codec_version")
    if m_cver < 1:
        fail(f"manifest.codec_version must be >= 1, got {m_cver}")

    digests = obj(manifest["file_sha256"], "manifest.file_sha256")
    # Codec SHA-256 is ALWAYS mandatory and never bypassed
    codec_expected = _check_digest(digests.get("codec_json"), "manifest.file_sha256.codec_json")
    _check_digest(digests.get("data_graph"), "manifest.file_sha256.data_graph")
    if manifest.get("query_graph_path") is not None:
        _check_digest(digests.get("query_graph"), "manifest.file_sha256.query_graph")
    if manifest.get("stream_path") is not None:
        _check_digest(digests.get("stream_update"), "manifest.file_sha256.stream_update")
    if manifest.get("dataset_layout_path") is not None:
        _check_digest(digests.get("dataset_layout"), "manifest.file_sha256.dataset_layout")

    if "codec_sha256" in manifest:
        if _check_digest(manifest["codec_sha256"], "manifest.codec_sha256") != codec_expected:
            fail("manifest.codec_sha256 disagrees with manifest.file_sha256.codec_json")

    raw_cpath = manifest["codec_path"]
    if type(raw_cpath) is not str or not raw_cpath:
        fail("manifest.codec_path must be a non-empty string")
    c_path = Path(raw_cpath)
    if not c_path.is_absolute():
        c_path = (directory / c_path).resolve()
    if not c_path.exists() or not c_path.is_file():
        fail(f"Codec file missing or not regular file: {c_path}")
    if c_path.stat().st_size > limits.max_metadata_bytes:
        fail(f"Codec size {c_path.stat().st_size} exceeds max_metadata_bytes={limits.max_metadata_bytes}")
    codec_raw_bytes = c_path.read_bytes()
    codec_disk_sha = sha256_hex(codec_raw_bytes)
    del codec_raw_bytes
    if codec_disk_sha != codec_expected:
        fail("SHA-256 mismatch for codec.json")

    codec_obj = DatasetCodec.from_json_file(c_path, max_bytes=limits.max_metadata_bytes)
    if codec_obj.dataset_id != ds_id:
        fail(f"Codec dataset_id ({codec_obj.dataset_id!r}) != manifest dataset_id ({ds_id!r})")
    if codec_obj.codec_version != m_cver:
        fail(f"Codec version ({codec_obj.codec_version}) != manifest codec_version ({m_cver})")
    if "codec_logical_sha256" in manifest:
        if _check_digest(manifest["codec_logical_sha256"], "manifest.codec_logical_sha256") != codec_obj.compute_sha256():
            fail("manifest.codec_logical_sha256 disagrees with decoded codec structure")

    return codec_obj, c_path, codec_disk_sha


def _has_incomplete_managed_bundle_markers(directory: Path) -> str | None:
    """Detect markers of an incomplete or damaged RF-40 managed bundle (RF40-F07)."""
    if os.path.lexists(directory / ".rf40-managed"):
        return ".rf40-managed"
    if os.path.lexists(directory / "codec.json") or os.path.lexists(directory / "runs"):
        return "codec.json/runs"
    for entry in directory.iterdir():
        if entry.name.startswith((".rf40-stage-", ".rf40-tmp-", ".if2-stage-")):
            return entry.name
    return None


def _verify_registered_dataset_semantics(
    manifest: dict,
    codec_obj: DatasetCodec,
    data: Graph,
    query: Graph,
    updates: list[Update],
    d_path: Path,
    q_path: Path,
    s_path: Path,
    val: dict,
    compat_rapidflow_text: dict,
) -> None:
    """Enforce semantic codec coverage, identity preservation, counts, and size invariants for registered datasets (R1-F04)."""
    if codec_obj.numeric_preserved is not True or manifest.get("preserve_numeric_codes") is not True:
        fail("Registered native dataset requires numeric_preserved=true in codec and preserve_numeric_codes=true in manifest")

    d_map = codec_obj.data_vertex_mapping
    if d_map.count != len(data.vertices):
        fail("Registered dataset codec data_vertex_mapping count disagrees with data.graph vertices")
    for v in data.vertices:
        if not d_map.contains_external(v.id):
            fail(f"Registered dataset vertex ID {v.id} absent from codec data_vertex_mapping")
        # Enforce exact identity semantics (key == val == v.id; rejects permuted explicit_list e.g. [1, 0, 2])
        if d_map.to_dense(v.id) != v.id or d_map.to_external(v.id) != v.id:
            fail(
                f"Registered dataset codec data_vertex_mapping must preserve exact identity "
                f"(vertex {v.id} maps dense={d_map.to_dense(v.id)}, external={d_map.to_external(v.id)})"
            )

    base_v = {code: tk[1] for tk, code in codec_obj.vertex_labels.items()}
    base_e = {code: tk[1] for tk, code in codec_obj.edge_labels.items()}

    for v in data.vertices:
        if v.label not in base_v or type(base_v[v.label]) is not int or base_v[v.label] != v.label:
            fail(f"Registered dataset codec vertex_labels missing or non-identity for data vertex label {v.label}")
    for e in data.edges:
        if e.label not in base_e or type(base_e[e.label]) is not int or base_e[e.label] != e.label:
            fail(f"Registered dataset codec edge_labels missing or non-identity for data edge label {e.label}")
    for u in updates:
        if u.label not in base_e or type(base_e[u.label]) is not int or base_e[u.label] != u.label:
            fail(f"Registered dataset codec edge_labels missing or non-identity for stream update label {u.label}")

    raw_qmap = manifest.get("query_vertex_mapping")
    if raw_qmap is None:
        fail("Registered dataset manifest with query.graph must include non-null query_vertex_mapping")
    q_ids = decode_id_map(raw_qmap, "manifest.query_vertex_mapping")
    observed_q = {v.id for v in query.vertices}
    if len(q_ids) != len(query.vertices) or set(q_ids) != observed_q or any(dk != dv for dk, dv in q_ids.items()):
        fail("Registered dataset manifest query_vertex_mapping must be an exact identity mapping over all query.graph vertices")

    full_v = dict(base_v)
    full_e = dict(base_e)
    q_ext = manifest.get("query_label_extensions") or {}
    if not isinstance(q_ext, dict):
        fail("manifest.query_label_extensions must be a JSON object")
    for scope, target_map in (("vertex", full_v), ("edge", full_e)):
        ext_tbl = q_ext.get(scope)
        if ext_tbl is not None:
            ext_dec = decode_label_table(ext_tbl, f"query_label_extensions.{scope}")
            for code, lbl_val in ext_dec.items():
                if type(lbl_val) is not int or lbl_val != code:
                    fail(f"Registered dataset query_label_extensions.{scope} must preserve numeric identity ({code} != {lbl_val!r})")
                if code in target_map or typed_key(lbl_val) in {typed_key(x) for x in target_map.values()}:
                    fail(f"query_label_extensions.{scope} collides with registered codec")
                target_map[code] = lbl_val

    for v in query.vertices:
        if v.label not in full_v:
            fail(f"Query vertex label {v.label} missing from registered codec + query_label_extensions")
    for e in query.edges:
        if e.label not in full_e:
            fail(f"Query edge label {e.label} missing from registered codec + query_label_extensions")

    counts = obj(manifest.get("counts"), "manifest.counts")
    expected_counts = {
        "data_vertices": len(data.vertices),
        "data_initial_edges": len(data.edges),
        "stream_updates": val["updates"],
        "peak_data_edges": val["peak_data_edges"],
        "query_vertices": len(query.vertices),
        "lambda_q": val["lambda_q"],
    }
    for cname, cactual in expected_counts.items():
        if type(counts.get(cname)) is not int or counts.get(cname) != cactual:
            fail(f"Registered dataset manifest counts.{cname}={counts.get(cname)!r} disagrees with actual {cactual}")

    fbytes = obj(manifest.get("file_bytes"), "manifest.file_bytes")
    for fn_key, p_obj in (("data_graph", d_path), ("query_graph", q_path), ("stream_update", s_path)):
        actual_sz = p_obj.stat().st_size
        if type(fbytes.get(fn_key)) is not int or fbytes.get(fn_key) != actual_sz:
            fail(f"Registered dataset manifest file_bytes.{fn_key}={fbytes.get(fn_key)!r} disagrees with actual {actual_sz}")

    decl_np = obj(manifest.get("native_profile"), "manifest.native_profile")
    compat_flag = decl_np.get("native_profile_compatible")
    if type(compat_flag) is not bool or compat_flag != bool(compat_rapidflow_text["native_profile_compatible"]):
        fail("Registered dataset manifest native_profile.native_profile_compatible disagrees with text files")
    viols = arr(decl_np.get("violations"), "manifest.native_profile.violations")
    if compat_flag != (not viols):
        fail("Registered dataset manifest native_profile.violations inconsistent with native_profile_compatible")


def read_rapidflow(
    input_dir: str | Path,
    k: int | None = None,
    *,
    allow_unverified_source: bool = False,
    allow_incomplete_managed_fallback: bool = False,
    limits: ResourceLimits = ResourceLimits(),
) -> tuple[dict, dict]:
    directory = Path(input_dir).resolve()
    if not directory.is_dir():
        fail(f"Input directory does not exist: {directory}")
    metadata_path = directory / "metadata.json"
    manifest_path = directory / "manifest.json"

    if os.path.lexists(metadata_path):
        if not os.path.isfile(metadata_path):
            fail("metadata.json is not a regular file")
        if metadata_path.stat().st_size > limits.max_metadata_bytes:
            fail(f"metadata.json size exceeds max_metadata_bytes={limits.max_metadata_bytes}")
        meta_bytes = metadata_path.read_bytes()
        try:
            metadata = obj(load_json_strict(meta_bytes.decode("utf-8-sig"), "metadata.json"), "metadata")
        except UnicodeDecodeError as exc:
            fail(f"metadata.json: invalid UTF-8: {exc}")
        required(metadata, ("metadata_version", "output_sha256"), "metadata")
        if metadata["metadata_version"] not in ("rf40-meta-v2", "if2-step2.2-v1"):
            fail(f"Unsupported metadata_version: {metadata['metadata_version']!r}")
        digests = _exact_keys(metadata["output_sha256"], GRAPH_FILES, "metadata.output_sha256")
        data, d_sha = _stream_parse_graph_bytes_and_hash(directory / "data.graph", "data.graph", limits=limits)
        query, q_sha = _stream_parse_graph_bytes_and_hash(directory / "query.graph", "query.graph", limits=limits, max_vertices=limits.max_query_vertices)
        updates, s_sha = _stream_parse_updates_bytes_and_hash(directory / "stream.update", limits=limits)
        file_hashes = {"data.graph": d_sha, "query.graph": q_sha, "stream.update": s_sha, "metadata.json": sha256_hex(meta_bytes)}
        del meta_bytes
        for fn in GRAPH_FILES:
            if file_hashes[fn] != _check_digest(digests[fn], "output_sha256." + fn):
                fail(f"SHA-256 mismatch for {fn}")
        return _restore_verified_bundle(
            query, data, updates, file_hashes, metadata, k, allow_unverified_source, limits=limits
        )

    if os.path.lexists(manifest_path):
        if not os.path.isfile(manifest_path):
            fail("manifest.json is not a regular file")
        if manifest_path.stat().st_size > limits.max_metadata_bytes:
            fail(f"manifest.json size exceeds max_metadata_bytes={limits.max_metadata_bytes}")
        man_bytes = manifest_path.read_bytes()
        try:
            manifest = obj(load_json_strict(man_bytes.decode("utf-8-sig"), "manifest.json"), "manifest")
        except UnicodeDecodeError as exc:
            fail(f"manifest.json: invalid UTF-8: {exc}")
        codec_obj, _cpath, codec_sha = _validate_manifest_and_codec_strict(directory, manifest, limits)

        if not manifest.get("query_graph_path") or not manifest.get("stream_path"):
            fail("Dataset manifest missing query_graph_path or stream_path for bundle reconstruction")
        d_path = Path(manifest["data_graph_path"])
        if not d_path.is_absolute():
            d_path = (directory / d_path).resolve()
        q_path = Path(manifest["query_graph_path"])
        if not q_path.is_absolute():
            q_path = (directory / q_path).resolve()
        s_path = Path(manifest["stream_path"])
        if not s_path.is_absolute():
            s_path = (directory / s_path).resolve()

        data, d_sha = _stream_parse_graph_bytes_and_hash(d_path, "data.graph", limits=limits)
        query, q_sha = _stream_parse_graph_bytes_and_hash(q_path, "query.graph", limits=limits, max_vertices=limits.max_query_vertices)
        updates, s_sha = _stream_parse_updates_bytes_and_hash(s_path, limits=limits)
        for key_name, actual in (("data_graph", d_sha), ("query_graph", q_sha), ("stream_update", s_sha)):
            expected = _check_digest(manifest["file_sha256"].get(key_name), f"manifest.file_sha256.{key_name}")
            if actual != expected:
                fail(f"Dataset SHA-256 mismatch for {key_name}")

        ds_layout_doc = None
        layout_sha = None
        if manifest.get("dataset_layout_path") is not None:
            lpath = Path(manifest["dataset_layout_path"])
            if not lpath.is_absolute():
                lpath = (directory / lpath).resolve()
            if not lpath.is_file() or lpath.stat().st_size > limits.max_metadata_bytes:
                fail(f"Dataset layout missing or exceeds max_metadata_bytes: {lpath}")
            lbytes = lpath.read_bytes()
            layout_sha = sha256_hex(lbytes)
            if layout_sha != _check_digest(manifest["file_sha256"].get("dataset_layout"), "manifest.file_sha256.dataset_layout"):
                fail("SHA-256 mismatch for dataset_layout")
            ds_layout_doc = obj(load_json_strict(lbytes.decode("utf-8-sig"), "dataset_layout"), "dataset_layout")
            if ds_layout_doc.get("layout_schema") != "rf40-dataset-layout-v1":
                fail(f"Unsupported dataset layout_schema: {ds_layout_doc.get('layout_schema')!r}")
            if ds_layout_doc.get("data_graph_sha256") != d_sha or ds_layout_doc.get("stream_update_sha256") != s_sha:
                fail("Dataset layout artifact hashes disagree with verified data.graph / stream.update")
            del lbytes

        file_hashes = {
            "data.graph": d_sha,
            "query.graph": q_sha,
            "stream.update": s_sha,
            "codec.json": codec_sha,
            "manifest.json": sha256_hex(man_bytes),
        }
        if layout_sha is not None:
            file_hashes["dataset_layout"] = layout_sha
        del man_bytes

        if manifest["storage_mode"] == "dataset" and "source_schema" in manifest:
            return _restore_verified_bundle(
                query, data, updates, file_hashes, manifest, k, allow_unverified_source,
                is_dataset_manifest=True, codec_obj=codec_obj, dataset_layout_doc=ds_layout_doc,
                limits=limits,
            )

        # Registered native dataset converts cleanly to APX JSON verifying recorded/supplied k,
        # raw identity IDs, codec coverage, counts, file sizes, and native profile consistency
        mk = manifest.get("k")
        use_k = integer(mk, "manifest.k") if mk is not None else integer(k, "--k")
        if k is not None and mk is not None and integer(k, "--k") != mk:
            fail("--k disagrees with manifest.k")
        wl = Workload("apx", manifest["dataset_id"], use_k, query, data, updates, {"case_id": manifest["dataset_id"]})
        val = validate_workload(wl, limits)
        compat = compute_compatibility(wl, validation=val, preserve_numeric_codes=True)
        _verify_registered_dataset_semantics(
            manifest, codec_obj, data, query, updates, d_path, q_path, s_path, val, compat["rapidflow_text"]
        )
        raw = _serialize_source(wl)
        return raw, {
            "mode": "dataset_text_to_apx",
            "source_schema": "rapidflow_text",
            "graph_file_hashes_verified": True,
            "source_evidence_verified": False,
            "source_hash_verification_status": "REGISTERED_NATIVE_TEXT_ONLY",
            "restored_object_logical_sha256": sha256_hex(canonical_bytes(raw)),
            "validation": val,
            "native_profile": compat["rapidflow_text"],
            "structural_graph_valid": True,
            "input_sha256": file_hashes,
            "native_runtime_tested": False,
        }

    # Neither metadata.json nor manifest.json present: detect incomplete managed bundle before fallback!
    marker = _has_incomplete_managed_bundle_markers(directory)
    if marker is not None and not allow_incomplete_managed_fallback:
        fail(
            f"Incomplete managed bundle detected at {directory} (found {marker!r} without metadata.json/manifest.json); "
            "refusing silent raw fallback conversion. Re-run conversion cleanly or pass --allow-incomplete-managed-fallback if intentional"
        )

    if k is None:
        fail("metadata.json is missing; supply --k for format conversion to APX (not source restoration)")
    data, d_sha = _stream_parse_graph_bytes_and_hash(directory / "data.graph", "data.graph", limits=limits)
    query, q_sha = _stream_parse_graph_bytes_and_hash(directory / "query.graph", "query.graph", limits=limits, max_vertices=limits.max_query_vertices)
    updates, s_sha = _stream_parse_updates_bytes_and_hash(directory / "stream.update", limits=limits)
    workload = Workload("apx", directory.name, integer(k, "--k"), query, data, updates, {"case_id": directory.name})
    validation = validate_workload(workload, limits)
    raw = _serialize_source(workload)
    compat = compute_compatibility(workload, validation=validation, preserve_numeric_codes=True)
    return raw, {
        "mode": "format_conversion",
        "source_schema": "rapidflow_text",
        "output_schema": "apx",
        "graph_file_hashes_verified": False,
        "selected_object_logical_sha256_verified": None,
        "restored_object_logical_sha256": sha256_hex(canonical_bytes(raw)),
        "numeric_policy": "preserve file integer IDs and labels as integers; no inferred original labels",
        "validation": validation,
        "native_profile": compat["rapidflow_text"],
        "structural_graph_valid": True,
        "source_evidence_verified": False,
        "source_hash_verification_status": "NO_SOURCE_METADATA_FORMAT_CONVERSION",
        "input_sha256": {"data.graph": d_sha, "query.graph": q_sha, "stream.update": s_sha},
        "native_runtime_tested": False,
    }


def write_json(raw: dict, output: str | Path, *, compact: bool = False) -> dict:
    try:
        if compact:
            text = json.dumps(raw, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
        else:
            text = json.dumps(raw, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        content = text.encode("utf-8")
        del text
    except (TypeError, ValueError, UnicodeError) as exc:
        fail(f"Cannot write restored JSON losslessly: {exc}")
    path = Path(output).absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = path.open("xb")
    except FileExistsError:
        fail(f"Output already exists; refusing to overwrite: {path}")
    try:
        with handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        if path.exists():
            path.unlink()
        raise
    return {"output": str(path), "output_raw_sha256": sha256_hex(content)}


def graph_to_json(
    input_dir: str | Path,
    output: str | Path,
    k: int | None = None,
    *,
    allow_unverified_source: bool = False,
    allow_incomplete_managed_fallback: bool = False,
    compact_json: bool = False,
    limits: ResourceLimits = ResourceLimits(),
) -> dict:
    raw, report = read_rapidflow(
        input_dir,
        k,
        allow_unverified_source=allow_unverified_source,
        allow_incomplete_managed_fallback=allow_incomplete_managed_fallback,
        limits=limits,
    )
    return {**report, **write_json(raw, output, compact=compact_json)}


def _add_limit_args(parser: argparse.ArgumentParser) -> None:
    dfl = ResourceLimits()
    parser.add_argument("--max-input-bytes", type=int, default=dfl.max_input_bytes)
    parser.add_argument("--max-vertices", type=int, default=dfl.max_vertices)
    parser.add_argument("--max-edges", type=int, default=dfl.max_edges)
    parser.add_argument("--max-updates", type=int, default=dfl.max_updates)
    parser.add_argument("--max-query-vertices", type=int, default=dfl.max_query_vertices)
    parser.add_argument("--max-metadata-bytes", type=int, default=dfl.max_metadata_bytes)


def _limits_from_args(args: argparse.Namespace) -> ResourceLimits:
    return ResourceLimits(
        max_input_bytes=args.max_input_bytes,
        max_vertices=args.max_vertices,
        max_edges=args.max_edges,
        max_updates=args.max_updates,
        max_query_vertices=args.max_query_vertices,
        max_metadata_bytes=args.max_metadata_bytes,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="direction", required=True)

    forward = commands.add_parser("json-to-graph", help="Convert ONE selected JSON workload to RapidFlow text")
    forward.add_argument("--input", required=True, type=Path)
    forward.add_argument("--output-dir", required=True, type=Path, help="Parent dir (lossless) or dataset dir (dataset mode)")
    forward.add_argument("--mode", choices=("lossless", "dataset"), default="lossless")
    forward.add_argument("--dataset-id", help="Dataset identifier for dataset mode")
    forward.add_argument("--stream-id", help="Stream identifier inside dataset mode (default: default)")
    forward.add_argument("--query-id", help="Query identifier inside dataset mode")
    forward.add_argument("--codec", type=Path, help="Use an existing immutable codec.json snapshot")
    forward.add_argument("--extend-codec", action="store_true", help="Append unseen labels into codec_v(N+1).json in dataset mode")
    forward.add_argument("--preserve-numeric-codes", action="store_true", help="Preserve nonnegative uint32 integer label codes")
    forward.add_argument("--native-strict", action="store_true", help="Reject inputs outside native integer/compatibility guarantees")
    _add_limit_args(forward)
    selection = forward.add_mutually_exclusive_group()
    selection.add_argument("--case-id", help="DSTAR-02 case or APX manifest case_id")
    selection.add_argument("--case-index", type=int, help="Zero-based nonblank record/case index")

    reverse = commands.add_parser("graph-to-json", help="Restore a converted/dataset bundle, or convert plain text with --k")
    reverse.add_argument("--input-dir", required=True, type=Path)
    reverse.add_argument("--output", required=True, type=Path)
    reverse.add_argument("--k", type=int, help="Required without metadata; must agree with metadata when present")
    reverse.add_argument("--allow-unverified-source", action="store_true",
                         help="Explicitly allow missing source logical hash; output marked unverified")
    reverse.add_argument("--allow-incomplete-managed-fallback", action="store_true",
                         help="Explicitly allow raw conversion when managed bundle lacks metadata/manifest")
    reverse.add_argument("--compact-json", action="store_true", help="Emit compact JSON output without indentation bloat")
    _add_limit_args(reverse)

    reg = commands.add_parser("register-dataset", help="Validate & register native .graph/.update files into codec.json + manifest.json")
    reg.add_argument("--data-graph", required=True, type=Path)
    reg.add_argument("--stream", type=Path)
    reg.add_argument("--query-graph", type=Path)
    reg.add_argument("--k", type=int)
    reg.add_argument("--output-dir", required=True, type=Path)
    reg.add_argument("--dataset-id")
    reg.add_argument("--no-preserve-numeric-codes", dest="preserve_numeric_codes", action="store_false", default=True)
    reg.add_argument("--native-strict", action="store_true")
    _add_limit_args(reg)

    args = parser.parse_args(argv)
    try:
        if args.direction == "json-to-graph":
            limits = _limits_from_args(args)
            workload = read_input(args.input, args.case_id, args.case_index, limits=limits)
            result = write_rapidflow(
                workload,
                args.output_dir,
                mode=args.mode,
                codec_path=args.codec,
                extend_codec=args.extend_codec,
                dataset_id=args.dataset_id,
                stream_id=args.stream_id,
                query_id=args.query_id,
                preserve_numeric_codes=args.preserve_numeric_codes,
                native_strict=args.native_strict,
                limits=limits,
            )
        elif args.direction == "graph-to-json":
            limits = _limits_from_args(args)
            result = graph_to_json(
                args.input_dir,
                args.output,
                args.k,
                allow_unverified_source=args.allow_unverified_source,
                allow_incomplete_managed_fallback=args.allow_incomplete_managed_fallback,
                compact_json=args.compact_json,
                limits=limits,
            )
        else:
            limits = _limits_from_args(args)
            result = register_existing_graph_dataset(
                args.data_graph,
                args.stream,
                args.query_graph,
                args.k,
                args.output_dir,
                dataset_id=args.dataset_id,
                preserve_numeric_codes=args.preserve_numeric_codes,
                native_strict=args.native_strict,
                limits=limits,
                edge_connectivity_fn=edge_connectivity_pairs,
            )
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except (ConversionError, OSError, UnicodeError, OverflowError, RecursionError) as exc:
        print(f"Conversion error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
