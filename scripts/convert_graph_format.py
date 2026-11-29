from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Any

UINT32_MAX = (1 << 32) - 1
INT64_MIN, INT64_MAX = -(1 << 63), (1 << 63) - 1
# Reserve UINT32_MAX and UINT32_MAX-1, consistent with APX capacity guards.
MAX_NATIVE_COUNT = UINT32_MAX - 2
MAX_NATIVE_EDGES = UINT32_MAX // 2
Label = int | str


class ConversionError(ValueError):
    """An invalid/ambiguous input or an unsafe output operation."""


def fail(message: str) -> None:
    raise ConversionError(message)


def obj(value: Any, context: str) -> dict:
    if not isinstance(value, dict):
        fail(f"{context}: expected object")
    return value


def arr(value: Any, context: str) -> list:
    if not isinstance(value, list):
        fail(f"{context}: expected array")
    return value


def required(value: dict, keys: tuple[str, ...], context: str) -> None:
    missing = [key for key in keys if key not in value]
    if missing:
        fail(f"{context}: missing required field(s): {', '.join(missing)}")


def integer(value: Any, context: str) -> int:
    if type(value) is not int:
        fail(f"{context}: expected integer (boolean/float/string/null rejected)")
    return value


def label(value: Any, context: str) -> Label:
    if type(value) not in (int, str):
        fail(f"{context}: label must be integer or string")
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            fail(f"{context}: label contains an unpaired Unicode surrogate")
    return value


def extras(value: dict, keys: tuple[str, ...]) -> dict:
    return {key: item for key, item in value.items() if key not in keys}


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            fail(f"JSON: duplicate object key {key!r}")
        result[key] = value
    return result


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        fail("JSON: non-finite number is forbidden")
    return value


def load_json(text: str, context: str = "input") -> Any:
    try:
        return json.loads(text, object_pairs_hook=_unique_object,
                          parse_float=_finite_float,
                          parse_constant=lambda token: fail(f"JSON: invalid constant {token}"))
    except json.JSONDecodeError as exc:
        fail(f"{context}: invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}")


@dataclass(frozen=True)
class Vertex:
    id: int
    label: Label
    extra: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Edge:
    u: int
    v: int
    label: Label
    extra: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Update:
    operation: str
    u: int
    v: int
    label: Label
    source_token: str
    extra: dict = field(default_factory=dict)


@dataclass
class Graph:
    vertices: list[Vertex]
    edges: list[Edge]
    extra: dict = field(default_factory=dict)


@dataclass
class Workload:
    schema: str
    case_id: str | int
    k: int
    query: Graph
    data: Graph
    updates: list[Update]
    extra: dict
    source: dict = field(default_factory=dict)
    source_text: str = ""
    logical_fingerprints: dict = field(default_factory=dict)


def detect_format(value: Any) -> str:
    value = obj(value, "input")
    candidates = []
    if any(key in value for key in ("query_edges", "query_vlabels", "G_before")):
        candidates.append("dstar02")
    if "stream" in value:
        candidates.append("dstar03")
    if "updates" in value:
        candidates.append("apx")
    if "cases" in value:
        candidates.append("apx_manifest")
    if len(candidates) != 1:
        fail("Cannot detect a unique source schema; expected DSTAR-02, DSTAR-03 or APX")
    return candidates[0]


def _case_id(value: Any) -> str | int:
    if type(value) not in (str, int) or value == "":
        fail("case ID must be a non-empty string or integer")
    return value


def _read_graph(raw: Any, schema: str, context: str) -> Graph:
    raw = obj(raw, context)
    required(raw, ("vertices", "edges"), context)
    vertices = []
    edges = []
    if schema == "dstar03":
        for key, item in obj(raw["vertices"], context + ".vertices").items():
            if type(key) is not str or not re.fullmatch(r"0|-?[1-9][0-9]*", key):
                fail(f"{context}.vertices: non-canonical integer ID {key!r}")
            vertices.append(Vertex(int(key), label(item, context + ".vertex label")))
        for index, item in enumerate(arr(raw["edges"], context + ".edges")):
            item = arr(item, f"{context}.edges[{index}]")
            if len(item) != 3:
                fail(f"{context}.edges[{index}]: expected [u, v, label]")
            edges.append(Edge(integer(item[0], context + ".edge.u"),
                              integer(item[1], context + ".edge.v"),
                              label(item[2], context + ".edge.label")))
    else:
        for index, item in enumerate(arr(raw["vertices"], context + ".vertices")):
            item = obj(item, f"{context}.vertices[{index}]")
            required(item, ("id", "label"), context + ".vertex")
            vertices.append(Vertex(integer(item["id"], context + ".vertex.id"),
                                   label(item["label"], context + ".vertex.label"),
                                   extras(item, ("id", "label"))))
        for index, item in enumerate(arr(raw["edges"], context + ".edges")):
            item = obj(item, f"{context}.edges[{index}]")
            required(item, ("u", "v", "label"), context + ".edge")
            edges.append(Edge(integer(item["u"], context + ".edge.u"),
                              integer(item["v"], context + ".edge.v"),
                              label(item["label"], context + ".edge.label"),
                              extras(item, ("u", "v", "label"))))
    return Graph(vertices, edges, extras(raw, ("vertices", "edges")))


def read_dstar02(raw: dict) -> Workload:
    raw = obj(raw, "DSTAR-02")
    core = ("query_edges", "query_vlabels", "query_elabels", "data_vlabels",
            "G_before", "update", "config")
    required(raw, core, "DSTAR-02")
    if not isinstance(raw["config"], str):
        fail("DSTAR-02.config must be a string")
    matches = re.findall(r"(?<!\w)k\s*=\s*([+-]?[0-9]+)(?=\s|[(),;]|$)", raw["config"])
    if len(matches) != 1:
        fail("DSTAR-02.config must contain exactly one integer k=...")
    qvl = arr(raw["query_vlabels"], "query_vlabels")
    qel = arr(raw["query_elabels"], "query_elabels")
    qe = arr(raw["query_edges"], "query_edges")
    if len(qe) != len(qel):
        fail("query_edges and query_elabels must have equal lengths")
    qvertices = [Vertex(i, label(item, "query_vlabels")) for i, item in enumerate(qvl)]
    qedges = []
    for index, item in enumerate(qe):
        item = arr(item, "query_edges item")
        if len(item) != 2:
            fail("query_edges item must have two endpoints")
        qedges.append(Edge(integer(item[0], "query edge.u"),
                           integer(item[1], "query edge.v"),
                           label(qel[index], "query_elabels")))
    dvl = arr(raw["data_vlabels"], "data_vlabels")
    if "N" in raw and integer(raw["N"], "N") != len(dvl):
        fail("N does not match data_vlabels length")
    data = Graph([Vertex(i, label(item, "data_vlabels")) for i, item in enumerate(dvl)], [])
    for item in arr(raw["G_before"], "G_before"):
        item = arr(item, "G_before item")
        if len(item) != 3:
            fail("G_before item must be [u, v, label]")
        data.edges.append(Edge(integer(item[0], "G_before.u"),
                               integer(item[1], "G_before.v"), label(item[2], "G_before.label")))
    item = obj(raw["update"], "update")
    required(item, ("kind", "edge", "label"), "update")
    token = item["kind"]
    if type(token) is not str or token not in ("INS", "DEL"):
        fail("DSTAR-02 update.kind must be INS or DEL")
    endpoints = arr(item["edge"], "update.edge")
    if len(endpoints) != 2:
        fail("update.edge must contain two IDs")
    update = Update("INSERT" if token == "INS" else "DELETE",
                    integer(endpoints[0], "update.u"), integer(endpoints[1], "update.v"),
                    label(item["label"], "update.label"), token,
                    extras(item, ("kind", "edge", "label")))
    saved = extras(raw, ("query_edges", "query_vlabels", "query_elabels",
                         "data_vlabels", "G_before", "update"))
    return Workload("dstar02", _case_id(raw.get("case", "case")), int(matches[0]),
                    Graph(qvertices, qedges), data, [update], saved)


def _verify_dstar03_fingerprints(raw: dict) -> dict:
    result = {"algorithm": "sha256", "canonicalization":
              "UTF-8 json.dumps(sort_keys=True,separators=(',',':'),ensure_ascii=False)",
              "verified": {}}
    for name, component in (("sha256_query", "query"), ("sha256_initial_graph", "initial_graph"),
                            ("sha256_stream", "stream"), ("sha256_workload", None)):
        if name not in raw:
            continue
        declared = raw[name]
        if type(declared) is not str or not re.fullmatch("[0-9a-f]{64}", declared):
            fail(f"{name}: expected a lowercase SHA-256 hex digest")
        content = {k: v for k, v in raw.items() if k != name} if component is None else raw[component]
        actual = sha256(canonical_bytes(content))
        if declared != actual:
            fail(f"{name}: logical fingerprint mismatch")
        result["verified"][name] = actual
    result["workload_excluded_field"] = "sha256_workload"
    return result


def read_dstar03(raw: dict) -> Workload:
    raw = obj(raw, "DSTAR-03")
    required(raw, ("initial_graph", "query", "stream", "k"), "DSTAR-03")
    query = _read_graph(raw["query"], "dstar03", "query")
    data = _read_graph(raw["initial_graph"], "dstar03", "initial_graph")
    updates = []
    for index, item in enumerate(arr(raw["stream"], "stream")):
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
        updates.append(Update(token, integer(endpoints[0], "stream.u"),
                              integer(endpoints[1], "stream.v"),
                              label(item["label"], "stream.label"), token,
                              extras(item, ("operation", "edge", "label"))))
    return Workload("dstar03", _case_id(raw.get("workload_id", "workload")),
                    integer(raw["k"], "k"), query, data, updates,
                    extras(raw, ("query", "initial_graph", "stream", "k")),
                    logical_fingerprints=_verify_dstar03_fingerprints(raw))


def read_apx_json(raw: dict) -> Workload:
    raw = obj(raw, "APX workload")
    required(raw, ("initial_graph", "query", "updates", "k"), "APX workload")
    query = _read_graph(raw["query"], "apx", "query")
    data = _read_graph(raw["initial_graph"], "apx", "initial_graph")
    aliases = {"+": "INSERT", "INSERT": "INSERT", "INS": "INSERT",
               "-": "DELETE", "DELETE": "DELETE", "DEL": "DELETE"}
    updates = []
    for index, item in enumerate(arr(raw["updates"], "updates")):
        item = obj(item, f"updates[{index}]")
        required(item, ("op", "u", "v", "label"), f"updates[{index}]")
        token = item["op"]
        if type(token) is not str or token not in aliases:
            fail(f"updates[{index}].op: unsupported operation")
        updates.append(Update(aliases[token], integer(item["u"], "update.u"),
                              integer(item["v"], "update.v"), label(item["label"], "update.label"),
                              token, extras(item, ("op", "u", "v", "label"))))
    return Workload("apx", _case_id(raw.get("case_id", "workload")),
                    integer(raw["k"], "k"), query, data, updates,
                    extras(raw, ("query", "initial_graph", "updates", "k")))


def _edge_key(u: int, v: int) -> tuple[int, int]:
    return min(u, v), max(u, v)


def _typed(value: Label) -> tuple[str, Label]:
    return ("int", value) if type(value) is int else ("str", value)


def _check_capacity(vertices: int, edges: int) -> None:
    if vertices > MAX_NATIVE_COUNT:
        fail("Vertex/label count exceeds reserved-safe native uint32 capacity")
    if edges > MAX_NATIVE_EDGES:
        fail("Undirected edge count exceeds native uint32 CSR capacity (2*E)")


def _graph_state(graph: Graph, context: str) -> tuple[dict[int, Label], dict]:
    _check_capacity(len(graph.vertices), len(graph.edges))
    vertices = {}
    for vertex in graph.vertices:
        integer(vertex.id, context + ".id")
        label(vertex.label, context + ".label")
        if vertex.id in vertices:
            fail(f"{context}: duplicate vertex ID {vertex.id}")
        vertices[vertex.id] = vertex.label
    if not vertices:
        fail(f"{context}: vertex universe cannot be empty")
    edges = {}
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


def edge_connectivity(graph: Graph) -> int:
    """Exact deterministic Stoer-Wagner global min-cut; no optional dependencies."""
    nodes = sorted(v.id for v in graph.vertices)
    if len(nodes) < 2:
        return 0
    adjacency = {u: {} for u in nodes}
    for edge in graph.edges:
        adjacency[edge.u][edge.v] = 1
        adjacency[edge.v][edge.u] = 1
    answer = len(graph.edges)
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


def validate_workload(workload: Workload) -> dict:
    qvertices, _ = _graph_state(workload.query, "query")
    vertices, state = _graph_state(workload.data, "initial_graph")
    if len(qvertices) < 2:
        fail("query must have at least two vertices")
    k = integer(workload.k, "k")
    lam = edge_connectivity(workload.query)
    if lam == 0:
        fail("query must be connected")
    if not 0 <= k < lam:
        fail(f"D-R threshold rejected: require 0 <= k < lambda(Q)={lam}, got k={k}")
    if "lambda_val" in workload.extra:
        if integer(workload.extra["lambda_val"], "lambda_val") != lam:
            fail("lambda_val does not match computed query edge connectivity")
    if workload.schema == "dstar02":
        config = workload.extra.get("config", "")
        if re.search(r"(?<!\w)(?:lambda|\u03bb)\s*=", config):
            declared = re.findall(
                r"(?<!\w)(?:lambda|\u03bb)\s*=\s*([+-]?[0-9]+)(?=\s|[(),;]|$)", config)
            if len(declared) != 1:
                fail("DSTAR-02 config: expected exactly one integer declared lambda")
            if int(declared[0]) != lam:
                fail(f"DSTAR-02 config declared lambda={declared[0]} does not match "
                     f"computed lambda(Q)={lam}; source config is not modified")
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
            if _typed(state[key]) != _typed(update.label):
                fail(prefix + ": deletion label mismatch")
            del state[key]
        else:
            fail(prefix + ": unsupported operation")
        _check_capacity(len(vertices), len(state))
        peak_edges = max(peak_edges, len(state))
    # Also verify that every retained extra can be written losslessly as UTF-8 JSON.
    try:
        canonical_bytes(workload.extra)
        canonical_bytes([u.extra for u in workload.updates])
        canonical_bytes([g.extra for g in (workload.data, workload.query)])
        canonical_bytes([x.extra for g in (workload.data, workload.query)
                         for x in [*g.vertices, *g.edges]])
    except (ValueError, TypeError, UnicodeError) as exc:
        fail(f"Source extras cannot be preserved as strict UTF-8 JSON: {exc}")
    return {"lambda_q": lam, "updates": len(workload.updates), "peak_data_edges": peak_edges}


def encode_ids(workload: Workload) -> dict[str, dict[int, int]]:
    return {name: {external: dense for dense, external in enumerate(sorted(v.id for v in graph.vertices))}
            for name, graph in (("G", workload.data), ("Q", workload.query))}


def encode_labels(workload: Workload) -> dict[str, dict[tuple, int]]:
    vertices = [v.label for graph in (workload.query, workload.data) for v in graph.vertices]
    edges = [e.label for graph in (workload.query, workload.data) for e in graph.edges]
    edges.extend(u.label for u in workload.updates)
    result = {}
    for name, values in (("vertex", vertices), ("edge", edges)):
        unique = sorted({_typed(item) for item in values})
        _check_capacity(len(unique), 0)
        # Dense nonnegative integer universes retain their existing codes naturally.
        result[name] = {key: index for index, key in enumerate(unique)}
    return result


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



def native_text_profile(workload: Workload) -> dict:
    """Check the documented RF-02 numeric profile, not native runtime behavior.

    Extended numeric text remains convertible to APX without silently changing
    any numeric ID/label. uint32/dense checks are reported separately.
    """
    validate_workload(workload)
    violations = []
    for name, graph in (("Q", workload.query), ("G", workload.data)):
        ids = [v.id for v in graph.vertices]
        if any(i < 0 for i in ids):
            violations.append(name + "_NEGATIVE_VERTEX_ID")
        if any(i > UINT32_MAX for i in ids):
            violations.append(name + "_VERTEX_ID_EXCEEDS_UINT32")
        if set(ids) != set(range(len(ids))):
            violations.append(name + "_SPARSE_VERTEX_IDS")
    for name, values in (
        ("VERTEX_LABEL", [v.label for g in (workload.query, workload.data) for v in g.vertices]),
        ("EDGE_LABEL", [e.label for g in (workload.query, workload.data) for e in g.edges] +
                       [u.label for u in workload.updates])):
        if any(type(value) is not int for value in values):
            violations.append(name + "_NOT_INTEGER")
        numbers = [value for value in values if type(value) is int]
        if any(value < 0 for value in numbers):
            violations.append(name + "_NEGATIVE")
        if any(value > UINT32_MAX for value in numbers):
            violations.append(name + "_EXCEEDS_UINT32")
    return {
        "profile": "documented RF-02: dense nonnegative IDs; unsigned uint32 IDs and labels",
        "uint32_min": 0, "uint32_max": UINT32_MAX,
        "structural_graph_valid": True, "validated": True,
        "native_profile_compatible": not violations, "violations": violations,
        "numeric_values_changed": False, "native_runtime_tested": False,
        "limitation": "Static graph/numeric checks only; no assertion of binary execution, "
                      "allocation feasibility or implementation-specific sentinel behavior"
    }


def _compatibility(workload: Workload, rapidflow_profile: dict) -> dict:
    all_labels = [v.label for g in (workload.query, workload.data) for v in g.vertices]
    all_labels += [e.label for g in (workload.query, workload.data) for e in g.edges]
    all_labels += [u.label for u in workload.updates]
    string_labels = {x for x in all_labels if type(x) is str}
    # Conservative file-wide scan: a matching string token may be from another
    # manifest record. It can flag risk, but can never hide a label escape risk.
    escaped = False
    for match in re.finditer(r'"(?:[^"\\]|\\.)*"', workload.source_text):
        token = match.group()
        if _has_unicode_escape(token) and json.loads(token) in string_labels:
            escaped = True
            break
    numbers = [v.id for g in (workload.query, workload.data) for v in g.vertices]
    numbers += [x for x in all_labels if type(x) is int]
    int64_ok = all(INT64_MIN <= x <= INT64_MAX for x in numbers)
    return {
        "rapidflow_text": rapidflow_profile,
        "apx_native": {
            "source_workload_schema_supported": workload.schema == "apx",
            "external_integers_fit_int64": int64_ok,
            "matching_label_unicode_escape_detected": escaped,
            "unicode_scan_scope": "whole input file, conservative for manifests",
            "direct_selected_workload_label_and_numeric_compatible":
                workload.schema == "apx" and int64_ok and not escaped,
            "p4a_ensure_ascii_label_roundtrip_safe":
                not any(_has_unicode_escape(json.dumps(s, ensure_ascii=True)) for s in string_labels),
            "unicode_limit": "json_mini.h converts each JSON Unicode escape to '?'; "
                             "text conversion preserves original labels in typed metadata",
            "native_runtime_tested": False
        }
    }


def _graph_text(graph: Graph, ids: dict, labels: dict) -> tuple[bytes, dict]:
    lines = [f"v {ids[v.id]} {labels['vertex'][_typed(v.label)]}"
             for v in sorted(graph.vertices, key=lambda v: ids[v.id])]
    indexed = sorted(enumerate(graph.edges), key=lambda item:
                     _edge_key(ids[item[1].u], ids[item[1].v]))
    layout = [None] * len(graph.edges)
    for output_index, (source_index, edge) in enumerate(indexed):
        u, v = ids[edge.u], ids[edge.v]
        lo, hi = _edge_key(u, v)
        lines.append(f"e {lo} {hi} {labels['edge'][_typed(edge.label)]}")
        layout[source_index] = {"output_index": output_index, "reversed": u > v,
                                "extra_fields": edge.extra}
    metadata = {"extra_fields": graph.extra,
                "vertex_order": [ids[v.id] for v in graph.vertices],
                "vertex_extra_fields": [{"dense_id": ids[v.id], "fields": v.extra}
                                        for v in graph.vertices if v.extra],
                "edge_records_in_source_order": layout}
    return ("\n".join(lines) + "\n").encode("ascii"), metadata


def _id_metadata(mapping: dict[int, int]) -> dict:
    return {"forward": [{"external_id": external, "dense_id": dense}
                        for external, dense in sorted(mapping.items())],
            "inverse": [{"dense_id": dense, "external_id": external}
                        for external, dense in sorted(mapping.items(), key=lambda item: item[1])]}


def _label_metadata(mapping: dict) -> dict:
    return {"forward": [{"type": key[0], "value": key[1], "code": code}
                        for key, code in sorted(mapping.items(), key=lambda item: item[1])],
            "inverse": [{"code": code, "type": key[0], "value": key[1]}
                        for key, code in sorted(mapping.items(), key=lambda item: item[1])]}


def _remove_owned_directory(path: Path, parent: Path) -> None:
    # Verify the resolved deletion target before any recursive filesystem action.
    resolved, boundary = path.resolve(), parent.resolve()
    if resolved.parent != boundary or path.is_symlink():
        fail(f"Refusing cleanup outside the owned output parent: {path}")
    shutil.rmtree(path)


def write_rapidflow(workload: Workload, output_dir: str | Path) -> dict:
    validation = validate_workload(workload)
    ids, labels = encode_ids(workload), encode_labels(workload)
    data, data_layout = _graph_text(workload.data, ids["G"], labels)
    query, query_layout = _graph_text(workload.query, ids["Q"], labels)
    stream_lines = [
        f"{'e' if u.operation == 'INSERT' else '-e'} "
        f"{ids['G'][u.u]} {ids['G'][u.v]} {labels['edge'][_typed(u.label)]}"
        for u in workload.updates
    ]
    stream = (("\n".join(stream_lines) + "\n") if stream_lines else "").encode("ascii")
    files = {"data.graph": data, "query.graph": query, "stream.update": stream}
    hashes = {name: sha256(content) for name, content in files.items()}
    metadata = {
        "metadata_version": "if2-step2.2-v1",
        "source_schema": workload.schema, "case_id": workload.case_id, "k": workload.k,
        "source": workload.source,
        "source_extra_fields": workload.extra,
        "id_mapping": {name: _id_metadata(mapping) for name, mapping in ids.items()},
        "label_mapping": {name: _label_metadata(mapping) for name, mapping in labels.items()},
        "label_policy": "sort typed (int before str), assign dense codes; no Unicode normalization",
        "layout": {"initial_graph": data_layout, "query": query_layout,
                   "updates": [{"source_operation": u.source_token, "extra_fields": u.extra}
                               for u in workload.updates]},
        "validation": validation,
        "dstar03_logical_fingerprints": workload.logical_fingerprints,
        "output_sha256": hashes,
        "metadata_self_hash": "not embedded; emitted by CLI to avoid a circular digest",
        "compatibility": _compatibility(workload, native_text_profile(Workload(
            "apx", "encoded", workload.k,
            _parse_graph_text(query, "query.graph"), _parse_graph_text(data, "data.graph"),
            _parse_update_text(stream), {}))),
        "recovery_scope": "selected workload only; graph topology must be read from text files; "
                          "JSON whitespace/object key order and unselected cases are not reconstructed"
    }
    try:
        files["metadata.json"] = (json.dumps(metadata, ensure_ascii=False, sort_keys=True,
                                             indent=2, allow_nan=False) + "\n").encode("utf-8")
    except (ValueError, TypeError, UnicodeError) as exc:
        fail(f"Cannot serialize metadata losslessly: {exc}")
    output_dir = Path(output_dir).resolve()
    seed = workload.extra.get("seed")
    identity = f"{workload.schema}_{workload.case_id}"
    if workload.schema == "dstar02" and seed is not None:
        identity += f"_seed{seed}"
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", identity).strip("._")[:80] or "case"
    suffix = sha256(canonical_bytes([workload.schema, workload.case_id, seed]))[:10]
    destination = output_dir / f"{slug}_{suffix}"
    output_dir.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(destination):
        fail(f"Output already exists; refusing to overwrite: {destination}")
    # Stage in the same filesystem. Claim final directory exclusively, then publish
    # metadata last. On failure clean up ONLY paths created by this invocation.
    staging = Path(tempfile.mkdtemp(prefix=".if2-stage-", dir=output_dir))
    owned = False
    try:
        for name, content in files.items():
            with (staging / name).open("xb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
        destination.mkdir(exist_ok=False)
        owned = True
        for name in files:
            (staging / name).rename(destination / name)
    except Exception:
        if owned:
            _remove_owned_directory(destination, output_dir)
        raise
    finally:
        _remove_owned_directory(staging, output_dir)
    return {"case_id": workload.case_id, "source_schema": workload.schema,
            "output_directory": str(destination),
            "sha256": {name: sha256(content) for name, content in files.items()},
            "validation": validation, "compatibility": metadata["compatibility"]}


def _select(records: list[tuple[Any, dict]], case_id: str | None,
            case_index: int | None, id_key: str) -> tuple[dict, dict]:
    if case_index is not None:
        if case_index < 0 or case_index >= len(records):
            fail(f"--case-index out of range: 0..{len(records)-1}")
        selected, provenance = records[case_index]
    elif case_id is not None:
        matches = [(r, p) for r, p in records if str(obj(r, "case").get(id_key)) == case_id]
        if len(matches) != 1:
            fail(f"--case-id {case_id!r}: expected one match, found {len(matches)}")
        selected, provenance = matches[0]
    else:
        if len(records) != 1:
            fail("Input contains multiple cases; select exactly one with --case-id or --case-index")
        selected, provenance = records[0]
    return obj(selected, "selected workload"), provenance


def read_input(path: str | Path, case_id: str | None = None,
               case_index: int | None = None) -> Workload:
    if case_id is not None and case_index is not None:
        fail("--case-id and --case-index are mutually exclusive")
    path = Path(path).resolve()
    raw_bytes = path.read_bytes()
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        fail(f"Input must be UTF-8: {exc}")
    container = {}
    if path.suffix.lower() == ".jsonl":
        records = []
        for line_number, line in enumerate(text.split("\n"), 1):
            if line.strip():
                record = load_json(line, f"JSONL physical line {line_number}")
                records.append((record, {"record_index": len(records),
                                         "physical_line_number": line_number}))
        raw, selection = _select(records, case_id, case_index, "case")
        schema = detect_format(raw)
        if schema != "dstar02":
            fail("JSONL input must contain independent DSTAR-02 cases")
        container = {"kind": "jsonl", "total_records": len(records)}
    else:
        document = load_json(text)
        schema = detect_format(document)
        if schema == "apx_manifest":
            cases = arr(document["cases"], "manifest.cases")
            records = [(item, {"manifest_case_index": index}) for index, item in enumerate(cases)]
            raw, selection = _select(records, case_id, case_index, "case_id")
            if detect_format(raw) != "apx":
                fail("Selected manifest case is not an APX workload")
            if "total_cases" in document and integer(document["total_cases"], "total_cases") != len(cases):
                fail("Manifest total_cases does not match cases length")
            container = {"kind": "apx_manifest", "total_cases": len(cases),
                         "extra_fields": extras(document, ("cases",))}
            schema = "apx"
        else:
            key = {"dstar02": "case", "dstar03": "workload_id", "apx": "case_id"}[schema]
            raw, selection = _select([(document, {"record_index": 0})], case_id, case_index, key)
            container = {"kind": "single_workload"}
    readers = {"dstar02": read_dstar02, "dstar03": read_dstar03, "apx": read_apx_json}
    workload = readers[schema](raw)
    workload.source_text = text
    workload.source = {"path": str(path), "input_raw_sha256": sha256(raw_bytes),
                       "input_size_bytes": len(raw_bytes), "container": container,
                       "selection": selection,
                       "selected_object_logical_sha256": sha256(canonical_bytes(raw)),
                       "selected_object_hash_kind": "canonical JSON, not raw file bytes"}
    return workload


# Reverse conversion reads topology only from the three text files.
GRAPH_FILES = ("data.graph", "query.graph", "stream.update")
READERS = {"dstar02": read_dstar02, "dstar03": read_dstar03, "apx": read_apx_json}


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        fail(f"Cannot read required file {path.name}: {exc}")


def _text_number(token: str, context: str) -> int:
    if not re.fullmatch(r"[+-]?[0-9]+", token):
        fail(f"{context}: expected decimal integer, got {token!r}")
    number = int(token)
    if not INT64_MIN <= number <= INT64_MAX:
        fail(f"{context}: text integer outside APX signed int64 range")
    return number


def _text_records(content: bytes, name: str):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        fail(f"{name}: invalid UTF-8: {exc}")
    for line_number, line in enumerate(text.split("\n"), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped == "c" or stripped.startswith("c "):
            continue
        yield line_number, stripped.split()


def _parse_graph_text(content: bytes, name: str) -> Graph:
    vertices, edges = [], []
    for number, tokens in _text_records(content, name):
        context = f"{name}:{number}"
        if tokens[0] == "v" and len(tokens) == 3:
            vertices.append(Vertex(_text_number(tokens[1], context),
                                   _text_number(tokens[2], context)))
        elif tokens[0] == "e" and len(tokens) == 4:
            edges.append(Edge(*(_text_number(t, context) for t in tokens[1:])))
        else:
            fail(f"{context}: expected 'v ID LABEL' or 'e U V LABEL'")
    return Graph(vertices, edges)


def _parse_update_text(content: bytes) -> list[Update]:
    updates = []
    for number, tokens in _text_records(content, "stream.update"):
        if len(tokens) != 4 or tokens[0] not in ("e", "-e"):
            fail(f"stream.update:{number}: expected 'e U V LABEL' or '-e U V LABEL'")
        u, v, lbl = (_text_number(t, f"stream.update:{number}") for t in tokens[1:])
        updates.append(Update("INSERT" if tokens[0] == "e" else "DELETE", u, v, lbl,
                              "+" if tokens[0] == "e" else "-"))
    return updates


def _digest(value: Any, context: str) -> str:
    if type(value) is not str or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        fail(f"{context}: expected lowercase SHA-256 hex digest")
    return value


def _exact_keys(value: Any, keys: tuple[str, ...], context: str) -> dict:
    value = obj(value, context)
    if set(value) != set(keys):
        fail(f"{context}: expected exactly fields {', '.join(keys)}")
    return value


def _mapping_ids(raw: Any, context: str) -> dict[int, int]:
    raw = _exact_keys(raw, ("forward", "inverse"), context)
    views = []
    for direction in ("forward", "inverse"):
        external_to_dense = {}
        seen_dense = set()
        for record in arr(raw[direction], context + "." + direction):
            record = _exact_keys(record, ("external_id", "dense_id"), context + ".entry")
            external = integer(record["external_id"], context + ".external_id")
            dense = integer(record["dense_id"], context + ".dense_id")
            if not 0 <= dense < MAX_NATIVE_COUNT:
                fail(context + ": dense ID outside native range")
            if external in external_to_dense or dense in seen_dense:
                fail(context + ": ID mapping is not a bijection (duplicate ID)")
            external_to_dense[external] = dense
            seen_dense.add(dense)
        views.append(external_to_dense)
    if views[0] != views[1]:
        fail(context + ": forward/inverse ID mappings disagree")
    if set(views[0].values()) != set(range(len(views[0]))):
        fail(context + ": dense IDs must cover 0..N-1 without gaps")
    return {dense: external for external, dense in views[0].items()}


def _mapping_labels(raw: Any, context: str) -> dict[int, Label]:
    raw = _exact_keys(raw, ("forward", "inverse"), context)
    views = []
    for direction in ("forward", "inverse"):
        typed_to_code = {}
        used_codes = set()
        for record in arr(raw[direction], context + "." + direction):
            record = _exact_keys(record, ("type", "value", "code"), context + ".entry")
            tag = record["type"]
            value = label(record["value"], context + ".value")
            if tag not in ("int", "str") or tag != _typed(value)[0]:
                fail(context + ": label type tag does not match value")
            code = integer(record["code"], context + ".code")
            if not 0 <= code < MAX_NATIVE_COUNT:
                fail(context + ": label code outside native range")
            key = _typed(value)
            if key in typed_to_code or code in used_codes:
                fail(context + ": label mapping is not a typed bijection")
            typed_to_code[key] = code
            used_codes.add(code)
        views.append(typed_to_code)
    if views[0] != views[1]:
        fail(context + ": forward/inverse label mappings disagree")
    if set(views[0].values()) != set(range(len(views[0]))):
        fail(context + ": label codes must cover 0..N-1 without gaps")
    return {code: key[1] for key, code in views[0].items()}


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


def _restore_graph(graph: Graph, layout: Any, ids: dict, labels: dict,
                   schema: str, context: str) -> Graph:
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
        vertices.append(Vertex(ids[dense], labels["vertex"][vertex.label],
                               vertex_extras.get(dense, {})))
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
        # Encoded static files use canonical endpoint orientation; reject inconsistent
        # metadata bundles rather than infer a different meaning for 'reversed'.
        if edge.u >= edge.v:
            fail(context + ": encoded static edge must have u < v")
        u, v = ids[edge.u], ids[edge.v]
        if record["reversed"]:
            u, v = v, u
        edges.append(Edge(u, v, labels["edge"][edge.label], extra))
    _permutation(indices, set(range(len(graph.edges))), context + ".edge output indices")
    return Graph(vertices, edges, graph_extra)


def _restore_updates(updates: list[Update], layout: Any, ids: dict, labels: dict,
                     schema: str) -> list[Update]:
    records = arr(layout, "layout.updates")
    if len(records) != len(updates):
        fail("layout.updates: update count does not match stream.update")
    operations = {
        "dstar02": {"INS": "INSERT", "DEL": "DELETE"},
        "dstar03": {"INSERT": "INSERT", "DELETE": "DELETE"},
        "apx": {"+": "INSERT", "-": "DELETE", "INS": "INSERT", "DEL": "DELETE",
                "INSERT": "INSERT", "DELETE": "DELETE"}}
    reserved = {"dstar02": ("kind", "edge", "label"),
                "dstar03": ("operation", "edge", "label"),
                "apx": ("op", "u", "v", "label")}
    restored = []
    for index, (update, raw) in enumerate(zip(updates, records)):
        record = _exact_keys(raw, ("source_operation", "extra_fields"), f"layout.updates[{index}]")
        token = record["source_operation"]
        if type(token) is not str or operations[schema].get(token) != update.operation:
            fail(f"layout.updates[{index}]: source operation disagrees with text")
        extra = _extra_fields(record["extra_fields"], reserved[schema], f"layout.updates[{index}].extra_fields")
        if update.u not in ids or update.v not in ids or update.label not in labels["edge"]:
            fail(f"stream.update[{index}]: unknown endpoint or label code")
        restored.append(Update(update.operation, ids[update.u], ids[update.v],
                               labels["edge"][update.label], token, extra))
    return restored


def _serialize_source(workload: Workload) -> dict:
    """Serialize recovered structures; every endpoint/edge came from text."""
    schema = workload.schema
    forbidden = {
        "dstar02": ("query_edges", "query_vlabels", "query_elabels", "data_vlabels", "G_before", "update"),
        "dstar03": ("initial_graph", "query", "stream", "k"),
        "apx": ("initial_graph", "query", "updates", "k")}
    raw = _extra_fields(workload.extra, forbidden[schema], "source_extra_fields")
    if schema == "dstar02":
        for graph in (workload.data, workload.query):
            if [v.id for v in graph.vertices] != list(range(len(graph.vertices))):
                fail("DSTAR-02 recovery requires the original implicit vertex ID order")
        if len(workload.updates) != 1:
            fail("DSTAR-02 recovery requires exactly one independent update")
        raw.update(query_vlabels=[v.label for v in workload.query.vertices],
                   query_edges=[[e.u, e.v] for e in workload.query.edges],
                   query_elabels=[e.label for e in workload.query.edges],
                   data_vlabels=[v.label for v in workload.data.vertices],
                   G_before=[[e.u, e.v, e.label] for e in workload.data.edges])
        update = workload.updates[0]
        raw["update"] = {**update.extra, "kind": update.source_token,
                         "edge": [update.u, update.v], "label": update.label}
        return raw

    def graph_value(graph: Graph):
        if schema == "dstar03":
            vertices = {str(v.id): v.label for v in graph.vertices}
            edges = [[e.u, e.v, e.label] for e in graph.edges]
        else:
            vertices = [{**v.extra, "id": v.id, "label": v.label} for v in graph.vertices]
            edges = [{**e.extra, "u": e.u, "v": e.v, "label": e.label} for e in graph.edges]
        return {**graph.extra, "vertices": vertices, "edges": edges}

    raw.update(k=workload.k, query=graph_value(workload.query),
               initial_graph=graph_value(workload.data))
    if schema == "dstar03":
        raw["stream"] = [{**u.extra, "operation": u.source_token,
                          "edge": [u.u, u.v], "label": u.label} for u in workload.updates]
    else:
        raw["updates"] = [{**u.extra, "op": u.source_token, "u": u.u, "v": u.v,
                           "label": u.label} for u in workload.updates]
    return raw


def _restore_with_metadata(query: Graph, data: Graph, updates: list[Update],
                           content: dict[str, bytes], metadata: Any,
                           supplied_k: int | None, allow_unverified_source: bool = False) -> tuple[dict, dict]:
    meta = obj(metadata, "metadata")
    required(meta, ("metadata_version", "source_schema", "case_id", "k", "source",
                    "source_extra_fields", "id_mapping", "label_mapping", "layout",
                    "validation", "output_sha256"), "metadata")
    if meta["metadata_version"] != "if2-step2.2-v1":
        fail("Unsupported metadata version")
    schema = meta["source_schema"]
    if type(schema) is not str or schema not in READERS:
        fail("metadata.source_schema: unsupported source schema")
    k = integer(meta["k"], "metadata.k")
    if supplied_k is not None and integer(supplied_k, "--k") != k:
        fail("--k disagrees with metadata.k; metadata is never overridden")
    for name in GRAPH_FILES:
        digests = _exact_keys(meta["output_sha256"], GRAPH_FILES, "metadata.output_sha256")
        if sha256(content[name]) != _digest(digests[name], "metadata.output_sha256." + name):
            fail(f"SHA-256 mismatch for {name}")
    # Verify graph topology/update legality before applying any external mapping.
    encoded = Workload("apx", "encoded", k, query, data, updates, {})
    encoded_validation = validate_workload(encoded)
    declared_validation = _exact_keys(meta["validation"], ("lambda_q", "updates", "peak_data_edges"),
                                       "metadata.validation")
    for name, actual in encoded_validation.items():
        if integer(declared_validation[name], "metadata.validation." + name) != actual:
            fail(f"metadata.validation.{name} disagrees with text")
    id_tables = _exact_keys(meta["id_mapping"], ("G", "Q"), "metadata.id_mapping")
    ids = {name: _mapping_ids(id_tables[name], "id_mapping." + name) for name in ("G", "Q")}
    label_tables = _exact_keys(meta["label_mapping"], ("vertex", "edge"), "metadata.label_mapping")
    labels = {name: _mapping_labels(label_tables[name], "label_mapping." + name)
              for name in ("vertex", "edge")}
    observed_vertex = {v.label for g in (query, data) for v in g.vertices}
    observed_edge = {e.label for g in (query, data) for e in g.edges}
    observed_edge.update(u.label for u in updates)
    if observed_vertex != set(labels["vertex"]) or observed_edge != set(labels["edge"]):
        fail("Label mappings must cover exactly all text label codes, with no unused entries")
    layouts = _exact_keys(meta["layout"], ("initial_graph", "query", "updates"), "metadata.layout")
    source_workload = Workload(
        schema, _case_id(meta["case_id"]), k,
        _restore_graph(query, layouts["query"], ids["Q"], labels, schema, "layout.query"),
        _restore_graph(data, layouts["initial_graph"], ids["G"], labels, schema, "layout.initial_graph"),
        _restore_updates(updates, layouts["updates"], ids["G"], labels, schema),
        obj(meta["source_extra_fields"], "source_extra_fields"))
    raw = _serialize_source(source_workload)
    recovered = READERS[schema](raw)  # Rechecks DSTAR-03 fingerprints and DSTAR-02 config.
    validation = validate_workload(recovered)
    if recovered.k != k or type(recovered.case_id) is not type(source_workload.case_id) or recovered.case_id != source_workload.case_id:
        fail("Restored k/case ID disagrees with metadata")
    source = obj(meta["source"], "metadata.source")
    digest = sha256(canonical_bytes(raw))
    selected_verified = None
    if "selected_object_logical_sha256" in source:
        expected = _digest(source["selected_object_logical_sha256"],
                           "source.selected_object_logical_sha256")
        if digest != expected:
            fail("Restored selected_object_logical_sha256 mismatch")
        selected_verified = True
    elif not allow_unverified_source:
        fail("Missing selected_object_logical_sha256: source restoration needs a logical "
             "source digest. Use --allow-unverified-source only for explicitly unverified recovery")
    if "dstar03_logical_fingerprints" in meta:
        if canonical_bytes(recovered.logical_fingerprints) != canonical_bytes(meta["dstar03_logical_fingerprints"]):
            fail("Restored DSTAR-03 logical fingerprints disagree with metadata")
    return raw, {"mode": "source_restoration" if selected_verified else "source_restoration_unverified",
                 "source_schema": schema,
                 "source_evidence_verified": bool(selected_verified),
                 "source_hash_verification_status": "LOGICAL_HASH_MATCH" if selected_verified else
                                                    "UNVERIFIED_SOURCE_HASH_MISSING",
                 "integrity_limitation": "Unkeyed hashes stored in metadata establish consistency; "
                                         "they do not authenticate maliciously rewritten metadata",
                 "graph_file_hashes_verified": True,
                 "selected_object_logical_sha256_verified": selected_verified,
                 "restored_object_logical_sha256": digest,
                 "dstar03_logical_fingerprints": recovered.logical_fingerprints,
                 "validation": validation, "native_runtime_tested": False}


def read_rapidflow(input_dir: str | Path, k: int | None = None, *,
                   allow_unverified_source: bool = False) -> tuple[dict, dict]:
    directory = Path(input_dir).resolve()
    content = {name: _read_bytes(directory / name) for name in GRAPH_FILES}
    metadata_path = directory / "metadata.json"
    meta_content = _read_bytes(metadata_path) if os.path.lexists(metadata_path) else None
    # Check digests before parsing so a modified bundle cannot be mistaken for an
    # unrelated parser error. The restoration path verifies them again internally.
    metadata = None
    if meta_content is not None:
        try:
            metadata = obj(load_json(meta_content.decode("utf-8-sig"), "metadata.json"), "metadata")
        except UnicodeDecodeError as exc:
            fail(f"metadata.json: invalid UTF-8: {exc}")
        required(metadata, ("output_sha256",), "metadata")
        digests = _exact_keys(metadata["output_sha256"], GRAPH_FILES, "metadata.output_sha256")
        for name in GRAPH_FILES:
            if sha256(content[name]) != _digest(digests[name], "output_sha256." + name):
                fail(f"SHA-256 mismatch for {name}")
    elif k is None:
        fail("metadata.json is missing; supply --k for format conversion to APX (not source restoration)")
    query = _parse_graph_text(content["query.graph"], "query.graph")
    data = _parse_graph_text(content["data.graph"], "data.graph")
    updates = _parse_update_text(content["stream.update"])
    if metadata is not None:
        raw, report = _restore_with_metadata(query, data, updates, content, metadata, k, allow_unverified_source)
    else:
        workload = Workload("apx", directory.name, integer(k, "--k"), query, data, updates,
                            {"case_id": directory.name})
        validation = validate_workload(workload)
        raw = _serialize_source(workload)
        report = {"mode": "format_conversion", "source_schema": "rapidflow_text",
                  "output_schema": "apx", "graph_file_hashes_verified": False,
                  "selected_object_logical_sha256_verified": None,
                  "restored_object_logical_sha256": sha256(canonical_bytes(raw)),
                  "numeric_policy": "preserve file integer IDs and labels as integers; no inferred original labels",
                  "validation": validation, "native_runtime_tested": False}
    profile_k = metadata["k"] if metadata is not None else integer(k, "--k")
    report["native_profile"] = native_text_profile(
        Workload("apx", "text", profile_k, query, data, updates, {}))
    report["structural_graph_valid"] = True
    if metadata is None:
        report["source_evidence_verified"] = False
        report["source_hash_verification_status"] = "NO_SOURCE_METADATA_FORMAT_CONVERSION"
    report["input_sha256"] = {name: sha256(value) for name, value in content.items()}
    if meta_content is not None:
        report["input_sha256"]["metadata.json"] = sha256(meta_content)
    return raw, report


def write_json(raw: dict, output: str | Path) -> dict:
    try:
        content = (json.dumps(raw, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        fail(f"Cannot write restored JSON losslessly: {exc}")
    path = Path(output).absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation rejects existing files, directories and symlinks.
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
        path.unlink()
        raise
    return {"output": str(path), "output_raw_sha256": sha256(content)}


def graph_to_json(input_dir: str | Path, output: str | Path, k: int | None = None, *,
                  allow_unverified_source: bool = False) -> dict:
    raw, report = read_rapidflow(input_dir, k, allow_unverified_source=allow_unverified_source)
    return {**report, **write_json(raw, output)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="direction", required=True)
    forward = commands.add_parser("json-to-graph",
                                  help="Convert ONE selected JSON workload to RapidFlow text")
    forward.add_argument("--input", required=True, type=Path)
    forward.add_argument("--output-dir", required=True, type=Path,
                         help="Parent directory; a fresh per-case subdirectory is created")
    selection = forward.add_mutually_exclusive_group()
    selection.add_argument("--case-id", help="DSTAR-02 case or APX manifest case_id")
    selection.add_argument("--case-index", type=int, help="Zero-based nonblank record/case index")
    reverse = commands.add_parser("graph-to-json",
                                  help="Restore a converted case, or convert plain text to APX with --k")
    reverse.add_argument("--input-dir", required=True, type=Path)
    reverse.add_argument("--output", required=True, type=Path)
    reverse.add_argument("--k", type=int,
                         help="Required without metadata; must agree with metadata when present")
    reverse.add_argument("--allow-unverified-source", action="store_true",
                         help="Explicitly allow a missing source logical hash; output is marked "
                              "unverified. Never bypasses a present mismatching hash")
    args = parser.parse_args(argv)
    try:
        if args.direction == "json-to-graph":
            workload = read_input(args.input, args.case_id, args.case_index)
            result = write_rapidflow(workload, args.output_dir)
        else:
            result = graph_to_json(args.input_dir, args.output, args.k,
                                   allow_unverified_source=args.allow_unverified_source)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except (ConversionError, OSError, UnicodeError, OverflowError, RecursionError) as exc:
        print(f"Conversion error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
