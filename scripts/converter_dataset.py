"""
Compact rf40-meta-v2 Layout, Dataset Storage Mode & Raw Graph Registration (Issue #40).

Implements:
- Ultra-compact v2 graph/update layout encoders & decoders (identity fast paths, hex
  reversal bitsets, run-length / packed operation tables, sparse extra fields)
- Backward-compatible v1 layout decoding without weakening integrity validation
- Reusable Dataset Mode directory storage:
    <dataset_dir>/
      codec.json (and optional explicit codec_vN.json snapshots)
      data.graph
      streams/<stream_id>.update
      queries/<query_id>/query.graph
      runs/<run_id>/manifest.json
- Direct validation & registration of native RapidFlow .graph / .update datasets
  (including --preserve-numeric-codes) without JSON conversion.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from typing import Any, Callable

from converter_codec import (
    ConversionError,
    DatasetCodec,
    IdMap,
    INT64_MAX,
    INT64_MIN,
    Label,
    MAX_NATIVE_COUNT,
    UINT32_MAX,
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
    _check_digest,
    _exact_keys,
)
from converter_io import (
    ResourceLimits,
    check_disk_headroom,
    iter_bounded_lines,
    pre_admit_input_file,
    publish_staged_bundle,
    write_bytes_hashed,
    write_lines_hashed,
)


def _bitset_encode(flags: list[bool]) -> dict[str, Any]:
    """Encode boolean edge reversal flags as compact hex bitset (or empty marker)."""
    if not any(flags):
        return {"kind": "none", "count": len(flags)}
    raw = bytearray((len(flags) + 7) // 8)
    for idx, flag in enumerate(flags):
        if flag:
            raw[idx >> 3] |= 1 << (idx & 7)
    return {"kind": "bitset_hex", "count": len(flags), "bits": raw.hex()}


def _bitset_decode(spec: Any, expected_len: int, context: str) -> list[bool]:
    if type(spec) is list:
        if len(spec) != expected_len:
            fail(f"{context}: reversed list length mismatch")
        flags = []
        for x in spec:
            if type(x) is not bool:
                fail(f"{context}: reversed entry must be boolean")
            flags.append(x)
        return flags
    m = obj(spec, context)
    kind = m.get("kind")
    count = integer(m.get("count"), f"{context}.count")
    if count != expected_len:
        fail(f"{context}: reversed count {count} != edges {expected_len}")
    if kind == "none":
        return [False] * expected_len
    if kind == "bitset_hex":
        hex_str = m.get("bits")
        if type(hex_str) is not str:
            fail(f"{context}.bits: expected hex string")
        try:
            raw = bytes.fromhex(hex_str)
        except ValueError as exc:
            fail(f"{context}.bits: invalid hex: {exc}")
        if len(raw) != (expected_len + 7) // 8:
            fail(f"{context}.bits: byte length mismatch")
        # Ensure unused trailing bits are zero
        rem = expected_len & 7
        if rem and (raw[-1] >> rem) != 0:
            fail(f"{context}.bits: non-zero padding bits")
        return [bool((raw[i >> 3] >> (i & 7)) & 1) for i in range(expected_len)]
    fail(f"{context}: unsupported reversed representation {kind!r}")
    return []


def encode_compact_graph_layout(
    graph_vertices,
    graph_edges,
    graph_extra: dict | None,
    id_map: dict[int, int],
    indexed_edges: list[tuple[int, Any]],
) -> dict[str, Any]:
    """
    Build a compact rf40-meta-v2 graph layout dict.
    - vertex_order: "identity" when input vertex dense IDs are strictly 0..N-1
    - edge_order: "identity" when source_index == output_index for every edge
    - edge_reversed: hex bitset (or "none") instead of M per-edge JSON dicts!
    """
    n_verts = len(graph_vertices)
    vert_order_ids = [id_map[v.id] for v in graph_vertices]
    if vert_order_ids == list(range(n_verts)):
        vertex_order: Any = "identity"
    else:
        vertex_order = vert_order_ids

    v_extras = [[id_map[v.id], v.extra] for v in graph_vertices if v.extra]

    m_edges = len(graph_edges)
    out_indices = [0] * m_edges
    rev_flags = [False] * m_edges
    e_extras: list[list[Any]] = []
    is_identity_edges = True
    for output_index, (source_index, edge) in enumerate(indexed_edges):
        out_indices[source_index] = output_index
        if output_index != source_index:
            is_identity_edges = False
        u, v = id_map[edge.u], id_map[edge.v]
        if u > v:
            rev_flags[source_index] = True
        if edge.extra:
            e_extras.append([source_index, edge.extra])

    if e_extras:
        e_extras.sort(key=lambda pair: pair[0])

    layout: dict[str, Any] = {
        "vertex_order": vertex_order,
        "edge_order": "identity" if is_identity_edges else out_indices,
        "edge_reversed": _bitset_encode(rev_flags),
    }
    if graph_extra:
        layout["extra_fields"] = graph_extra
    if v_extras:
        layout["vertex_extra_fields"] = v_extras
    if e_extras:
        layout["edge_extra_fields"] = e_extras
    return layout


def decode_compact_graph_layout(
    layout_raw: Any,
    n_verts: int,
    n_edges: int,
    schema: str,
    context: str,
) -> tuple[dict, list[int], dict[int, dict], list[int], list[bool], dict[int, dict]]:
    """
    Decode a compact rf40-meta-v2 graph layout into:
    (graph_extra, vertex_order, vertex_extras_by_dense, edge_output_indices, edge_reversed_flags, edge_extras_by_source)
    """
    m = obj(layout_raw, context)
    allowed_keys = {
        "extra_fields", "vertex_order", "vertex_extra_fields",
        "edge_order", "edge_reversed", "edge_extra_fields",
    }
    unknown = set(m) - allowed_keys
    if unknown:
        fail(f"{context}: unknown layout field(s): {sorted(unknown)}")
    required(m, ("vertex_order", "edge_order", "edge_reversed"), context)

    graph_extra = obj(m.get("extra_fields", {}), f"{context}.extra_fields")
    if set(graph_extra).intersection(("vertices", "edges")):
        fail(f"{context}.extra_fields: collides with core fields")
    if schema == "dstar02" and graph_extra:
        fail(f"{context}: DSTAR-02 has no graph-object extra fields")

    vo = m["vertex_order"]
    if vo == "identity":
        vertex_order = list(range(n_verts))
    else:
        arr_vo = arr(vo, f"{context}.vertex_order")
        seen: set[int] = set()
        vertex_order = []
        for idx in arr_vo:
            d = integer(idx, f"{context}.vertex_order")
            if not 0 <= d < n_verts or d in seen:
                fail(f"{context}.vertex_order: invalid or duplicate dense vertex ID {d}")
            seen.add(d)
            vertex_order.append(d)
        if len(vertex_order) != n_verts:
            fail(f"{context}.vertex_order: expected permutation of 0..{n_verts - 1}")

    v_extras: dict[int, dict] = {}
    for entry in arr(m.get("vertex_extra_fields", []), f"{context}.vertex_extra_fields"):
        pair = arr(entry, f"{context}.vertex_extra_fields.entry")
        if len(pair) != 2:
            fail(f"{context}.vertex_extra_fields: expected [dense_id, fields]")
        dense = integer(pair[0], f"{context}.vertex_extra_fields.dense_id")
        if not 0 <= dense < n_verts or dense in v_extras:
            fail(f"{context}.vertex_extra_fields: invalid or duplicate dense_id {dense}")
        fields = obj(pair[1], f"{context}.vertex_extra_fields.fields")
        if set(fields).intersection(("id", "label")):
            fail(f"{context}.vertex_extra_fields: collides with core fields")
        v_extras[dense] = dict(fields)
    if schema != "apx" and v_extras:
        fail(f"{context}: source schema cannot represent per-vertex extra fields")

    eo = m["edge_order"]
    if eo == "identity":
        edge_out_indices = list(range(n_edges))
    else:
        arr_eo = arr(eo, f"{context}.edge_order")
        seen_e: set[int] = set()
        edge_out_indices = []
        for idx in arr_eo:
            oi = integer(idx, f"{context}.edge_order")
            if not 0 <= oi < n_edges or oi in seen_e:
                fail(f"{context}.edge_order: invalid or duplicate output index {oi}")
            seen_e.add(oi)
            edge_out_indices.append(oi)
        if len(edge_out_indices) != n_edges:
            fail(f"{context}.edge_order: expected permutation of 0..{n_edges - 1}")

    rev_flags = _bitset_decode(m["edge_reversed"], n_edges, f"{context}.edge_reversed")

    e_extras: dict[int, dict] = {}
    for entry in arr(m.get("edge_extra_fields", []), f"{context}.edge_extra_fields"):
        pair = arr(entry, f"{context}.edge_extra_fields.entry")
        if len(pair) != 2:
            fail(f"{context}.edge_extra_fields: expected [source_index, fields]")
        sidx = integer(pair[0], f"{context}.edge_extra_fields.index")
        if not 0 <= sidx < n_edges or sidx in e_extras:
            fail(f"{context}.edge_extra_fields: invalid or duplicate source_index {sidx}")
        fields = obj(pair[1], f"{context}.edge_extra_fields.fields")
        if set(fields).intersection(("u", "v", "label")):
            fail(f"{context}.edge_extra_fields: collides with core fields")
        e_extras[sidx] = dict(fields)
    if schema != "apx" and e_extras:
        fail(f"{context}: source schema cannot represent per-edge extra fields")

    return graph_extra, vertex_order, v_extras, edge_out_indices, rev_flags, e_extras


def encode_compact_updates_layout(updates) -> dict[str, Any]:
    """
    Encode stream updates compactly using RLE runs (or indexed table if high alternation)
    plus sparse per-update extra fields.
    """
    n = len(updates)
    if n == 0:
        return {"count": 0, "op_runs": []}

    runs: list[list[Any]] = []
    cur_tok = updates[0].source_token
    cur_cnt = 1
    u_extras: list[list[Any]] = []
    if updates[0].extra:
        u_extras.append([0, updates[0].extra])

    for i in range(1, n):
        upd = updates[i]
        tok = upd.source_token
        if tok == cur_tok:
            cur_cnt += 1
        else:
            runs.append([cur_tok, cur_cnt])
            cur_tok = tok
            cur_cnt = 1
        if upd.extra:
            u_extras.append([i, upd.extra])
    runs.append([cur_tok, cur_cnt])

    out: dict[str, Any] = {"count": n}
    if len(runs) <= max(64, n // 4):
        out["op_runs"] = runs
    else:
        palette: list[str] = []
        tok_to_idx: dict[str, int] = {}
        digits: list[str] = []
        for upd in updates:
            tok = upd.source_token
            idx = tok_to_idx.get(tok)
            if idx is None:
                idx = len(palette)
                if idx >= 10:
                    # Fallback to runs if unusually >10 token variants
                    out["op_runs"] = runs
                    break
                tok_to_idx[tok] = idx
                palette.append(tok)
            digits.append(str(idx))
        if "op_runs" not in out:
            out["op_table"] = palette
            out["op_packed"] = "".join(digits)

    if u_extras:
        out["extra_fields"] = u_extras
    return out


def decode_compact_updates_layout(
    layout_raw: Any,
    n_updates: int,
    schema: str,
) -> tuple[list[str], dict[int, dict]]:
    """Decode compact updates layout into (source_tokens, extras_by_index)."""
    m = obj(layout_raw, "layout.updates")
    allowed = {"count", "op_runs", "op_table", "op_packed", "extra_fields"}
    unknown = set(m) - allowed
    if unknown:
        fail(f"layout.updates: unknown field(s): {sorted(unknown)}")
    count = integer(m.get("count"), "layout.updates.count")
    if count != n_updates:
        fail(f"layout.updates.count ({count}) disagrees with stream.update ({n_updates})")

    tokens: list[str] = []
    if "op_runs" in m:
        if "op_table" in m or "op_packed" in m:
            fail("layout.updates: cannot combine op_runs and op_table/op_packed")
        for run in arr(m["op_runs"], "layout.updates.op_runs"):
            pair = arr(run, "layout.updates.op_runs.entry")
            if len(pair) != 2 or type(pair[0]) is not str:
                fail("layout.updates.op_runs: expected [token, count]")
            rcount = integer(pair[1], "layout.updates.op_runs.count")
            if rcount <= 0:
                fail("layout.updates.op_runs: run count must be positive")
            tokens.extend([pair[0]] * rcount)
    elif "op_table" in m and "op_packed" in m:
        palette = arr(m["op_table"], "layout.updates.op_table")
        for p in palette:
            if type(p) is not str:
                fail("layout.updates.op_table: tokens must be strings")
        packed = m["op_packed"]
        if type(packed) is not str or len(packed) != n_updates:
            fail("layout.updates.op_packed: expected string of length equal to update count")
        for ch in packed:
            if not ch.isdigit():
                fail("layout.updates.op_packed: invalid non-digit token index")
            pidx = int(ch)
            if pidx >= len(palette):
                fail("layout.updates.op_packed: index out of range")
            tokens.append(palette[pidx])
    else:
        fail("layout.updates: expected op_runs or op_table+op_packed")

    if len(tokens) != n_updates:
        fail(f"layout.updates: decoded {len(tokens)} tokens != expected {n_updates}")

    reserved = {
        "dstar02": ("kind", "edge", "label"),
        "dstar03": ("operation", "edge", "label"),
        "apx": ("op", "u", "v", "label"),
    }[schema]
    u_extras: dict[int, dict] = {}
    for entry in arr(m.get("extra_fields", []), "layout.updates.extra_fields"):
        pair = arr(entry, "layout.updates.extra_fields.entry")
        if len(pair) != 2:
            fail("layout.updates.extra_fields: expected [index, fields]")
        uidx = integer(pair[0], "layout.updates.extra_fields.index")
        if not 0 <= uidx < n_updates or uidx in u_extras:
            fail(f"layout.updates.extra_fields: invalid or duplicate index {uidx}")
        fields = obj(pair[1], "layout.updates.extra_fields.fields")
        if set(fields).intersection(reserved):
            fail("layout.updates.extra_fields: collides with reserved fields")
        u_extras[uidx] = dict(fields)

    return tokens, u_extras


def slugify(text: str, max_len: int = 72) -> str:
    s = re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("._")[:max_len]
    return s or "item"


def _hash_lines_in_memory(lines_iter, encoding: str = "ascii") -> tuple[str, int]:
    """Compute SHA-256 and byte size directly in streaming RAM buffers (zero temp disk writes)."""
    hasher = hashlib.sha256()
    total = 0
    buf: list[str] = []
    for line in lines_iter:
        buf.append(line)
        if len(buf) >= 4096:
            chunk = "".join(buf).encode(encoding)
            buf.clear()
            hasher.update(chunk)
            total += len(chunk)
    if buf:
        chunk = "".join(buf).encode(encoding)
        buf.clear()
        hasher.update(chunk)
        total += len(chunk)
    return hasher.hexdigest(), total


def _acquire_exclusive_lock(lock_path: Path, *, wait_seconds: float = 0.0, err_message: str = "") -> None:
    """Acquire exclusive lock via O_CREAT|O_EXCL, optionally waiting up to wait_seconds."""
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while True:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            return
        except FileExistsError:
            if wait_seconds <= 0.0 or time.monotonic() >= deadline:
                fail(err_message or f"Concurrent lock active at {lock_path}; refusing unsafe write")
            time.sleep(0.01)


def _verify_existing_regular_hash(target_path: Path, expected_digest: str, verify_identical: bool, label: str) -> tuple[str, int, str]:
    if target_path.is_symlink() or not target_path.is_file():
        fail(f"Refusing non-regular file target: {target_path}")
    ex_hash = hashlib.sha256()
    ex_size = 0
    with target_path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            ex_hash.update(chunk)
            ex_size += len(chunk)
    actual_digest = ex_hash.hexdigest()
    if verify_identical and actual_digest != expected_digest:
        fail(
            f"{label} mismatch at {target_path}: existing file differs "
            f"({actual_digest[:12]} vs {expected_digest[:12]}). Do not reuse incompatible IDs/codec!"
        )
    return actual_digest, ex_size, "reused_verified"


def _write_shared_artifact_or_verify_identical(
    target_path: Path,
    lines_iter_factory: Callable[[], Any],
    verify_identical: bool = True,
) -> tuple[str, int, str]:
    """
    Write an immutable dataset artifact (data.graph, stream.update, query.graph)
    atomically via temporary staging + lock file if absent, OR verify exact
    SHA-256 identity in streaming RAM without touching temp disk if already present!
    """
    if os.path.islink(target_path):
        fail(f"Refusing symlink target: {target_path}")
    target_path = target_path.resolve()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    digest, _ = _hash_lines_in_memory(lines_iter_factory(), encoding="ascii")

    if os.path.lexists(target_path):
        return _verify_existing_regular_hash(target_path, digest, verify_identical, "Dataset immutable artifact")

    lock_path = target_path.with_suffix(target_path.suffix + ".lock")
    _acquire_exclusive_lock(
        lock_path,
        wait_seconds=2.0,
        err_message=f"Concurrent lock active at {lock_path}; refusing unsafe write",
    )

    stage_dir: Path | None = None
    try:
        if os.path.lexists(target_path):
            return _verify_existing_regular_hash(target_path, digest, verify_identical, "Dataset immutable artifact")
        stage_dir = Path(tempfile.mkdtemp(prefix=".rf40-tmp-", dir=target_path.parent))
        tmp_path = stage_dir / target_path.name
        written_digest, size = write_lines_hashed(tmp_path, lines_iter_factory(), encoding="ascii")
        tmp_path.replace(target_path)
        return written_digest, size, "created"
    finally:
        if stage_dir is not None:
            shutil.rmtree(stage_dir, ignore_errors=True)
        if lock_path.exists():
            lock_path.unlink()


def _write_shared_bytes_or_verify_identical(
    target_path: Path,
    content: bytes,
    *,
    max_bytes: int | None = None,
) -> tuple[str, int, str]:
    if os.path.islink(target_path):
        fail(f"Refusing symlink target: {target_path}")
    if max_bytes is not None and len(content) > max_bytes:
        fail(f"Shared metadata size {len(content)} bytes exceeds max_metadata_bytes={max_bytes}")
    target_path = target_path.resolve()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    digest = sha256_hex(content)

    # Fast read-only path: immutable shared target already exists -> verify SHA-256 without lock contention
    if os.path.lexists(target_path):
        if target_path.is_symlink() or not target_path.is_file():
            fail(f"Refusing non-regular target: {target_path}")
        existing_bytes = target_path.read_bytes()
        if sha256_hex(existing_bytes) != digest:
            fail(f"Dataset shared metadata mismatch at {target_path}")
        return digest, len(existing_bytes), "reused_verified"

    # Stage inside invocation-unique temp dir FIRST so concurrent barrier tests stage cleanly
    stage_dir = Path(tempfile.mkdtemp(prefix=".rf40-shbyte-", dir=target_path.parent))
    try:
        tmp_file = stage_dir / target_path.name
        write_bytes_hashed(tmp_file, content)

        lock_path = target_path.with_suffix(target_path.suffix + ".lock")
        _acquire_exclusive_lock(
            lock_path,
            wait_seconds=2.0,
            err_message=f"Concurrent lock active at {lock_path}; refusing unsafe shared metadata write",
        )
        try:
            if os.path.lexists(target_path):
                return _verify_existing_regular_hash(target_path, digest, True, "Dataset shared metadata")
            tmp_file.replace(target_path)
            return digest, len(content), "created"
        finally:
            if lock_path.exists():
                lock_path.unlink()
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def write_dataset_mode(
    workload,
    dataset_dir: Path,
    *,
    dataset_id: str | None = None,
    stream_id: str | None = None,
    query_id: str | None = None,
    codec_path: Path | None = None,
    extend_codec: bool = False,
    preserve_numeric_codes: bool = False,
    native_strict: bool = False,
    validation: dict,
    compatibility_fn: Callable,
    limits: ResourceLimits,
) -> dict[str, Any]:
    """
    Write / reuse a dataset-level structured layout:
      <dataset_dir>/codec.json  (or supplied --codec snapshot; with --extend-codec -> codec_v<N>.json)
      <dataset_dir>/data.graph
      <dataset_dir>/streams/<stream_id>.update
      <dataset_dir>/queries/<query_id>/query.graph
      <dataset_dir>/runs/<run_slug>/manifest.json
    """
    if os.path.islink(dataset_dir):
        fail(f"Refusing symlink dataset directory: {dataset_dir}")
    dataset_dir = dataset_dir.resolve()
    dataset_dir.mkdir(parents=True, exist_ok=True)
    st_id = stream_id or "default"
    q_id = query_id or slugify(f"{workload.schema}_{workload.case_id}")

    check_disk_headroom(dataset_dir, limits.min_free_disk_bytes, limits)

    # Check native-strict rules upfront if requested
    if native_strict:
        apx_pre = compatibility_fn(workload, precheck_only=True)["apx_native"]
        if not apx_pre["external_integers_fit_int64"]:
            fail("Native strict rejection: external integers exceed APX int64 range")
        if not apx_pre["execution_config_valid"]:
            fail(f"Native strict rejection: invalid execution config: {apx_pre['execution_config_violations']}")

    default_codec_file = dataset_dir / "codec.json"
    if codec_path is not None and os.path.islink(codec_path):
        fail(f"Refusing symlink --codec path: {codec_path}")
    resolved_codec_file = codec_path.resolve() if codec_path is not None else default_codec_file

    if os.path.lexists(resolved_codec_file):
        base_codec = DatasetCodec.from_json_file(resolved_codec_file, max_bytes=limits.max_metadata_bytes)
        if base_codec.data_vertex_mapping.raw_identity_sparse:
            fail(
                f"Codec at {resolved_codec_file} uses raw_identity_sparse (from by-reference register-dataset) "
                "and cannot be supplied to dense json-to-graph encoding"
            )
        if dataset_id is not None and dataset_id != base_codec.dataset_id:
            fail(
                f"Dataset identity mismatch: supplied --dataset-id {dataset_id!r} != existing codec dataset_id "
                f"{base_codec.dataset_id!r}"
            )
        ds_id = base_codec.dataset_id
    elif codec_path is not None:
        fail(f"Supplied --codec path does not exist: {codec_path}")
    else:
        ds_id = dataset_id or dataset_dir.name
        data_ext_ids = [v.id for v in workload.data.vertices]
        data_v_lbls = {typed_key(v.label) for v in workload.data.vertices}
        data_e_lbls = {typed_key(e.label) for e in workload.data.edges}
        data_e_lbls.update(typed_key(u.label) for u in workload.updates)
        base_codec = DatasetCodec.build_from_data_and_stream(
            ds_id, data_ext_ids, data_v_lbls, data_e_lbls, preserve_numeric=preserve_numeric_codes
        )
        base_codec.write_exclusive_new_or_verify(resolved_codec_file, max_bytes=limits.max_metadata_bytes)

    # Verify full dataset data vertex universe against base_codec (not count alone!)
    g_ext_ids = [v.id for v in workload.data.vertices]
    for ext_id in g_ext_ids:
        _ = base_codec.data_vertex_mapping.to_dense(ext_id)
    if base_codec.data_vertex_mapping.count != len(g_ext_ids):
        fail(
            f"Dataset data vertex count ({len(g_ext_ids)}) disagrees with frozen codec "
            f"({base_codec.data_vertex_mapping.count})"
        )

    # Check that ALL data/stream labels are already in base_codec (or error unless extend_codec)
    needed_v = {typed_key(v.label) for v in workload.data.vertices}
    needed_e = {typed_key(e.label) for e in workload.data.edges} | {typed_key(u.label) for u in workload.updates}
    missing_data_v = needed_v - set(base_codec.vertex_labels)
    missing_data_e = needed_e - set(base_codec.edge_labels)
    if (missing_data_v or missing_data_e) and not extend_codec:
        fail(
            f"Frozen codec misses data/stream label(s) (vertex={len(missing_data_v)}, edge={len(missing_data_e)}). "
            "Pass --extend-codec to create an explicit append-only codec snapshot."
        )

    q_v_lbls = {typed_key(v.label) for v in workload.query.vertices}
    q_e_lbls = {typed_key(e.label) for e in workload.query.edges}

    active_codec = base_codec
    active_codec_file = resolved_codec_file
    if extend_codec:
        all_v = needed_v | q_v_lbls
        all_e = needed_e | q_e_lbls
        extended = base_codec.extend_append_only(all_v, all_e)
        if extended is not base_codec:
            active_codec = extended
            active_codec_file = dataset_dir / f"codec_v{active_codec.codec_version}.json"
            active_codec.write_exclusive_new_or_verify(active_codec_file, max_bytes=limits.max_metadata_bytes)
        full_v, full_e = active_codec.vertex_labels, active_codec.edge_labels
        q_extensions = {"vertex": {}, "edge": {}}
    else:
        # Resolve any unseen query labels strictly into query-local ephemeral extensions!
        full_v, full_e, q_extensions = active_codec.resolve_query_labels(q_v_lbls, q_e_lbls)

    # Native query canonical vertex ID mapping: sorted ascending external vertex ID
    q_id_map = IdMap.from_external_ids(v.id for v in workload.query.vertices)
    g_id_map = active_codec.data_vertex_mapping

    # Line generators (streaming, minimal RAM)
    def data_lines():
        # Emit sorted by dense_id
        ext_to_v = {v.id: v for v in workload.data.vertices}
        for d in range(g_id_map.count):
            v = ext_to_v[g_id_map.to_external(d)]
            yield f"v {d} {full_v[typed_key(v.label)]}\n"
        ext_to_v.clear()
        indexed = sorted(
            enumerate(workload.data.edges),
            key=lambda item: (
                min(g_id_map.to_dense(item[1].u), g_id_map.to_dense(item[1].v)),
                max(g_id_map.to_dense(item[1].u), g_id_map.to_dense(item[1].v)),
            ),
        )
        for _si, edge in indexed:
            du, dv = g_id_map.to_dense(edge.u), g_id_map.to_dense(edge.v)
            lo, hi = (du, dv) if du < dv else (dv, du)
            yield f"e {lo} {hi} {full_e[typed_key(edge.label)]}\n"

    def stream_lines():
        for upd in workload.updates:
            tok = "e" if upd.operation == "INSERT" else "-e"
            du, dv = g_id_map.to_dense(upd.u), g_id_map.to_dense(upd.v)
            lc = full_e[typed_key(upd.label)]
            yield f"{tok} {du} {dv} {lc}\n"

    def query_lines():
        ext_to_v = {v.id: v for v in workload.query.vertices}
        for d in range(q_id_map.count):
            v = ext_to_v[q_id_map.to_external(d)]
            yield f"v {d} {full_v[typed_key(v.label)]}\n"
        ext_to_v.clear()
        q_indexed = sorted(
            enumerate(workload.query.edges),
            key=lambda item: (
                min(q_id_map.to_dense(item[1].u), q_id_map.to_dense(item[1].v)),
                max(q_id_map.to_dense(item[1].u), q_id_map.to_dense(item[1].v)),
            ),
        )
        for _si, edge in q_indexed:
            du, dv = q_id_map.to_dense(edge.u), q_id_map.to_dense(edge.v)
            lo, hi = (du, dv) if du < dv else (dv, du)
            yield f"e {lo} {hi} {full_e[typed_key(edge.label)]}\n"

    data_file = dataset_dir / "data.graph"
    stream_file = dataset_dir / "streams" / f"{slugify(st_id)}.update"
    query_dir = dataset_dir / "queries" / slugify(q_id)
    query_file = query_dir / "query.graph"

    data_sha, data_bytes, data_state = _write_shared_artifact_or_verify_identical(data_file, data_lines)
    stream_sha, stream_bytes, stream_state = _write_shared_artifact_or_verify_identical(stream_file, stream_lines)
    query_sha, query_bytes, query_state = _write_shared_artifact_or_verify_identical(query_file, query_lines)

    # Compact layout metadata inside run manifest so round-trip restoration also works!
    g_dense_dict = {v.id: g_id_map.to_dense(v.id) for v in workload.data.vertices}
    g_indexed = sorted(
        enumerate(workload.data.edges),
        key=lambda item: (
            min(g_dense_dict[item[1].u], g_dense_dict[item[1].v]),
            max(g_dense_dict[item[1].u], g_dense_dict[item[1].v]),
        ),
    )
    q_dense_dict = {v.id: q_id_map.to_dense(v.id) for v in workload.query.vertices}
    q_indexed = sorted(
        enumerate(workload.query.edges),
        key=lambda item: (
            min(q_dense_dict[item[1].u], q_dense_dict[item[1].v]),
            max(q_dense_dict[item[1].u], q_dense_dict[item[1].v]),
        ),
    )
    data_layout = encode_compact_graph_layout(workload.data.vertices, workload.data.edges, workload.data.extra, g_dense_dict, g_indexed)
    query_layout = encode_compact_graph_layout(workload.query.vertices, workload.query.edges, workload.query.extra, q_dense_dict, q_indexed)
    updates_layout = encode_compact_updates_layout(workload.updates)

    # Validate compatibility profile
    compat = compatibility_fn(
        workload,
        full_v_map=full_v,
        full_e_map=full_e,
        g_id_map=g_id_map,
        q_id_map=q_id_map,
        validation=validation,
    )
    if native_strict and not compat["rapidflow_text"]["native_profile_compatible"]:
        fail(f"Native strict mode rejected encoded profile: {compat['rapidflow_text']['violations']}")

    run_seed = workload.extra.get("seed") if workload.extra else None
    run_id_base = slugify(f"{q_id}_k{workload.k}_{st_id}")
    run_suffix = sha256_hex(canonical_bytes([workload.schema, workload.case_id, workload.k, q_id, st_id, run_seed]))[:8]
    run_dir_parent = dataset_dir / "runs"
    run_dir = run_dir_parent / f"{run_id_base}_{run_suffix}"

    # Externalize shared dataset archival layout (RF40-F08 + R1-F07 content-addressed layout identity!)
    ds_layout_obj = {
        "layout_schema": "rf40-dataset-layout-v1",
        "data_graph_sha256": data_sha,
        "stream_update_sha256": stream_sha,
        "initial_graph": data_layout,
        "updates": updates_layout,
    }
    ds_layout_bytes = (json.dumps(ds_layout_obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    if len(ds_layout_bytes) > limits.max_metadata_bytes:
        fail(f"Dataset layout size {len(ds_layout_bytes)} exceeds max_metadata_bytes={limits.max_metadata_bytes}")
    layout_content_sha = sha256_hex(ds_layout_bytes)
    layout_file = dataset_dir / "layouts" / f"{data_sha[:12]}_{stream_sha[:12]}_{layout_content_sha[:16]}_layout.json"
    layout_sha, _layout_bytes_len, _layout_state = _write_shared_bytes_or_verify_identical(
        layout_file, ds_layout_bytes, max_bytes=limits.max_metadata_bytes
    )

    codec_sha_disk = sha256_hex(active_codec_file.read_bytes())

    manifest: dict[str, Any] = {
        "manifest_schema": "rf40-dataset-manifest-v1",
        "storage_mode": "dataset",
        "dataset_id": ds_id,
        "run_id": run_dir.name,
        "query_id": q_id,
        "stream_id": st_id,
        "source_schema": workload.schema,
        "case_id": workload.case_id,
        "k": workload.k,
        "source": workload.source,
        "source_extra_fields": workload.extra or {},
        "codec_version": active_codec.codec_version,
        "codec_sha256": codec_sha_disk,
        "codec_logical_sha256": active_codec.compute_sha256(),
        "codec_path": os.path.relpath(active_codec_file, run_dir),
        "data_graph_path": os.path.relpath(data_file, run_dir),
        "query_graph_path": os.path.relpath(query_file, run_dir),
        "stream_path": os.path.relpath(stream_file, run_dir),
        "dataset_layout_path": os.path.relpath(layout_file, run_dir),
        "file_sha256": {
            "data_graph": data_sha,
            "query_graph": query_sha,
            "stream_update": stream_sha,
            "codec_json": codec_sha_disk,
            "dataset_layout": layout_sha,
        },
        "file_bytes": {
            "data_graph": data_bytes,
            "query_graph": query_bytes,
            "stream_update": stream_bytes,
        },
        "artifact_reuse_status": {
            "data_graph": data_state,
            "stream_update": stream_state,
            "query_graph": query_state,
        },
        "query_vertex_mapping": q_id_map.to_compact_json(),
        "query_canonical_order": "sorted_ascending_external_vertex_id",
        "query_label_extensions": {
            "vertex": label_table_to_compact_json(q_extensions["vertex"]) if q_extensions["vertex"] else None,
            "edge": label_table_to_compact_json(q_extensions["edge"]) if q_extensions["edge"] else None,
        },
        "label_policy": "dataset-codec-v1 typed (int before str); query-local ephemeral extensions",
        "layout": {
            "query": query_layout,
        },
        "validation": validation,
        "dstar03_logical_fingerprints": workload.logical_fingerprints,
        "compatibility": compat,
    }

    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if len(manifest_bytes) > limits.max_metadata_bytes:
        fail(f"Run manifest size {len(manifest_bytes)} exceeds max_metadata_bytes={limits.max_metadata_bytes}")

    def stage_run(staging: Path) -> tuple[list[str], str]:
        write_bytes_hashed(staging / ".rf40-managed", b'{"schema":"rf40-managed-v1","kind":"dataset_run"}\n')
        write_bytes_hashed(staging / "manifest.json", manifest_bytes)
        return [".rf40-managed"], "manifest.json"

    publish_staged_bundle(run_dir_parent, run_dir, stage_run)

    return {
        "mode": "dataset",
        "case_id": workload.case_id,
        "source_schema": workload.schema,
        "dataset_directory": str(dataset_dir),
        "run_directory": str(run_dir),
        "manifest_path": str(run_dir / "manifest.json"),
        "codec_path": str(active_codec_file),
        "codec_version": active_codec.codec_version,
        "artifact_reuse_status": manifest["artifact_reuse_status"],
        "sha256": {
            "data.graph": data_sha,
            "query.graph": query_sha,
            "stream.update": stream_sha,
            "codec.json": codec_sha_disk,
            "manifest.json": sha256_hex(manifest_bytes),
        },
        "validation": validation,
        "compatibility": compat,
    }


def _stream_parse_graph_file(
    path: Path,
    context: str,
    max_vertices: int,
    max_edges: int,
    limits: ResourceLimits,
    *,
    return_edge_state: bool = False,
) -> tuple[str, int, dict[int, int], set[int], set[int], list[str], int, dict[tuple[int, int], int]]:
    """
    Validate a native RapidFlow .graph file using bounded streaming chunked lines.
    Checks G/Q vertex IDs and label numeric constraints including reserved APX sentinels.
    """
    hasher = hashlib.sha256()
    size_bytes = 0
    verts: dict[int, int] = {}
    edges_state: dict[tuple[int, int], int] = {}
    v_labels: set[int] = set()
    e_labels: set[int] = set()
    edge_count = 0

    with path.open("rb") as fb:
        for lineno, raw_line in iter_bounded_lines(fb, limits.max_line_bytes, limits.max_input_bytes):
            hasher.update(raw_line)
            size_bytes += len(raw_line)
            if lineno == 1 and raw_line.startswith(b"\xef\xbb\xbf"):
                raw_line = raw_line[3:]
            try:
                text = raw_line.decode("utf-8")
            except UnicodeDecodeError as exc:
                fail(f"{context}:{lineno}: invalid UTF-8: {exc}")
            stripped = text.strip()
            if not stripped or stripped.startswith("#") or stripped == "c" or stripped.startswith("c "):
                continue
            toks = stripped.split()
            if toks[0] == "v" and len(toks) == 3:
                if len(verts) + 1 > max_vertices:
                    fail(f"{context}: vertex count exceeds limit {max_vertices}")
                vid = _parse_int64(toks[1], f"{context}:{lineno}")
                vlbl = _parse_int64(toks[2], f"{context}:{lineno}")
                if vid in verts:
                    fail(f"{context}:{lineno}: duplicate vertex ID {vid}")
                verts[vid] = vlbl
                v_labels.add(vlbl)
            elif toks[0] == "e" and len(toks) == 4:
                edge_count += 1
                if edge_count > max_edges:
                    fail(f"{context}: edge count exceeds limit {max_edges}")
                u = _parse_int64(toks[1], f"{context}:{lineno}")
                v = _parse_int64(toks[2], f"{context}:{lineno}")
                elbl = _parse_int64(toks[3], f"{context}:{lineno}")
                if u == v or u not in verts or v not in verts:
                    fail(f"{context}:{lineno}: invalid edge endpoints ({u}, {v})")
                key = (u, v) if u < v else (v, u)
                if key in edges_state:
                    fail(f"{context}:{lineno}: duplicate undirected edge {key}")
                edges_state[key] = elbl
                e_labels.add(elbl)
            else:
                fail(f"{context}:{lineno}: expected 'v ID LABEL' or 'e U V LABEL'")

    check_capacity(len(verts), len(edges_state))
    if not verts:
        fail(f"{context}: graph cannot be empty")

    violations: list[str] = []
    if set(verts.keys()) != set(range(len(verts))):
        if any(i < 0 for i in verts):
            violations.append(f"{context}_NEGATIVE_VERTEX_ID")
        if any(i > MAX_NATIVE_COUNT for i in verts):
            violations.append(f"{context}_VERTEX_ID_RESERVED_OR_EXCEEDS_UINT32")
        violations.append(f"{context}_SPARSE_VERTEX_IDS")
    for name, lset in ((f"{context}_VERTEX_LABEL", v_labels), (f"{context}_EDGE_LABEL", e_labels)):
        if any(x < 0 for x in lset):
            violations.append(f"{name}_NEGATIVE")
        if any(x > MAX_NATIVE_COUNT for x in lset):
            violations.append(f"{name}_RESERVED_OR_EXCEEDS_UINT32")
    ecount = len(edges_state)
    return (
        hasher.hexdigest(), size_bytes, verts, v_labels, e_labels, violations,
        ecount, edges_state if return_edge_state else {},
    )


def _parse_int64(tok: str, context: str) -> int:
    if re.fullmatch(r"[+-]?[0-9]+", tok) is None:
        fail(f"{context}: expected integer token, got {tok!r}")
    val = int(tok)
    if not INT64_MIN <= val <= INT64_MAX:
        fail(f"{context}: integer {val} outside int64 range")
    return val


def register_existing_graph_dataset(
    data_graph: Path,
    stream_path: Path | None,
    query_graph: Path | None,
    k: int | None,
    output_dir: Path,
    *,
    dataset_id: str | None = None,
    preserve_numeric_codes: bool = True,
    native_strict: bool = False,
    limits: ResourceLimits = ResourceLimits(),
    edge_connectivity_fn: Callable[[list[int], list[tuple[int, int]]], int] | None = None,
) -> dict[str, Any]:
    """
    Fast by-reference registration path for native RapidFlow .graph / .update datasets.
    Because raw text files are referenced unchanged (not rewritten/remapped), registration
    requires strict numeric identity (preserve_numeric_codes=True) with every observed text
    code faithfully mapped inside codec.json (RF40-F01, F02, F06, F07).
    """
    if not preserve_numeric_codes:
        fail(
            "register-dataset registers existing raw files by reference and cannot remap labels with "
            "--no-preserve-numeric-codes; use json-to-graph or omit --no-preserve-numeric-codes"
        )

    output_dir = output_dir.resolve()
    if os.path.lexists(output_dir / "manifest.json") or os.path.lexists(output_dir / "codec.json"):
        fail(f"Output already exists in {output_dir}; refusing to overwrite registered dataset")
    check_disk_headroom(output_dir, limits.min_free_disk_bytes, limits)

    data_graph = data_graph.resolve()
    pre_admit_input_file(data_graph, limits)
    d_sha, d_bytes, d_verts, d_vlbls, d_elbls, d_viols, d_ecount, edges_state = _stream_parse_graph_file(
        data_graph, "G", limits.max_vertices, limits.max_edges, limits,
        return_edge_state=(stream_path is not None),
    )

    peak_edges = d_ecount
    upd_count = 0
    s_sha = None
    s_bytes = 0
    s_elbls: set[int] = set()
    s_viols: list[str] = []
    if stream_path is not None:
        stream_path = stream_path.resolve()
        pre_admit_input_file(stream_path, limits)
        s_hash = hashlib.sha256()
        with stream_path.open("rb") as fb:
            for lineno, raw_line in iter_bounded_lines(fb, limits.max_line_bytes, limits.max_input_bytes):
                s_hash.update(raw_line)
                s_bytes += len(raw_line)
                if lineno == 1 and raw_line.startswith(b"\xef\xbb\xbf"):
                    raw_line = raw_line[3:]
                try:
                    s = raw_line.decode("utf-8").strip()
                except UnicodeDecodeError as exc:
                    fail(f"stream:{lineno}: invalid UTF-8: {exc}")
                if not s or s.startswith("#") or s == "c" or s.startswith("c "):
                    continue
                toks = s.split()
                if len(toks) != 4 or toks[0] not in ("e", "-e"):
                    fail(f"stream:{lineno}: expected 'e U V LABEL' or '-e U V LABEL'")
                upd_count += 1
                if upd_count > limits.max_updates:
                    fail(f"stream: update count exceeds limit {limits.max_updates}")
                u = _parse_int64(toks[1], f"stream:{lineno}")
                v = _parse_int64(toks[2], f"stream:{lineno}")
                el = _parse_int64(toks[3], f"stream:{lineno}")
                if u == v or u not in d_verts or v not in d_verts:
                    fail(f"stream:{lineno}: invalid endpoint ({u}, {v})")
                key = (u, v) if u < v else (v, u)
                if toks[0] == "e":
                    if key in edges_state:
                        fail(f"stream:{lineno}: duplicate insert of existing edge {key}")
                    edges_state[key] = el
                    if len(edges_state) > limits.max_edges:
                        fail(f"stream:{lineno}: peak edge count {len(edges_state)} exceeds limit {limits.max_edges}")
                else:
                    if key not in edges_state:
                        fail(f"stream:{lineno}: deletion of nonexistent edge {key}")
                    if edges_state[key] != el:
                        fail(f"stream:{lineno}: deletion label mismatch")
                    del edges_state[key]
                check_capacity(len(d_verts), len(edges_state))
                peak_edges = max(peak_edges, len(edges_state))
                s_elbls.add(el)
        s_sha = s_hash.hexdigest()
        edges_state.clear()
        if any(x < 0 for x in s_elbls):
            s_viols.append("STREAM_EDGE_LABEL_NEGATIVE")
        if any(x > MAX_NATIVE_COUNT for x in s_elbls):
            s_viols.append("STREAM_EDGE_LABEL_RESERVED_OR_EXCEEDS_UINT32")

    q_sha = None
    q_bytes = 0
    q_verts: dict[int, int] = {}
    q_viols: list[str] = []
    q_vlbls: set[int] = set()
    q_elbls: set[int] = set()
    lam = None
    q_edge_pairs: list[tuple[int, int]] = []
    if query_graph is not None:
        query_graph = query_graph.resolve()
        pre_admit_input_file(query_graph, limits)
        q_sha, q_bytes, q_verts, q_vlbls, q_elbls, q_viols, _, q_es = _stream_parse_graph_file(
            query_graph, "Q", limits.max_query_vertices, limits.max_edges, limits, return_edge_state=True,
        )
        if len(q_verts) < 2:
            fail("Query graph must have at least two vertices")
        if edge_connectivity_fn is not None:
            q_edge_pairs = list(q_es.keys())
            lam = edge_connectivity_fn(sorted(q_verts.keys()), q_edge_pairs)
            if lam == 0:
                fail("Query graph must be connected")
            if k is not None and not (0 <= k < lam):
                fail(f"D-R threshold rejected: require 0 <= k < lambda(Q)={lam}, got k={k}")
        q_es.clear()

    all_viols = d_viols + s_viols + q_viols
    if native_strict and all_viols:
        fail(f"Native strict registration rejected non-native dataset: {all_viols}")

    all_e_lbls = d_elbls | s_elbls
    ds_id = dataset_id or data_graph.stem
    # Validate all Q labels also fit uint32 range before building identity codec!
    for sname, qset in (("query vertex", q_vlbls), ("query edge", q_elbls)):
        for x in sorted(qset):
            if x < 0 or x > MAX_NATIVE_COUNT:
                fail(f"Raw by-reference registration rejects invalid {sname} label {x}")

    codec = DatasetCodec.build_raw_identity(ds_id, d_verts.keys(), d_vlbls, all_e_lbls)
    _, _, q_ext = codec.resolve_query_labels(
        {("int", x) for x in q_vlbls},
        {("int", x) for x in q_elbls},
    )

    q_id_map = IdMap.from_external_ids(q_verts.keys(), raw_identity=True) if query_graph is not None else None
    codec_bytes = codec.serialize_json_bytes()
    if len(codec_bytes) > limits.max_metadata_bytes:
        fail(f"Codec size {len(codec_bytes)} exceeds max_metadata_bytes={limits.max_metadata_bytes}")
    codec_sha = sha256_hex(codec_bytes)

    manifest: dict[str, Any] = {
        "manifest_schema": "rf40-dataset-manifest-v1",
        "storage_mode": "registered_native_dataset",
        "dataset_id": ds_id,
        "preserve_numeric_codes": True,
        "codec_version": codec.codec_version,
        "codec_sha256": codec_sha,
        "codec_logical_sha256": codec.compute_sha256(),
        "codec_path": "codec.json",
        "data_graph_path": str(data_graph),
        "stream_path": str(stream_path) if stream_path else None,
        "query_graph_path": str(query_graph) if query_graph else None,
        "k": k,
        "file_sha256": {
            "data_graph": d_sha,
            "stream_update": s_sha,
            "query_graph": q_sha,
            "codec_json": codec_sha,
        },
        "file_bytes": {
            "data_graph": d_bytes,
            "stream_update": s_bytes,
            "query_graph": q_bytes,
        },
        "counts": {
            "data_vertices": len(d_verts),
            "data_initial_edges": d_ecount,
            "stream_updates": upd_count,
            "peak_data_edges": peak_edges,
            "query_vertices": len(q_verts) if query_graph else None,
            "lambda_q": lam,
        },
        "query_vertex_mapping": q_id_map.to_compact_json() if q_id_map is not None else None,
        "query_label_extensions": {
            "vertex": label_table_to_compact_json(q_ext["vertex"]) if q_ext["vertex"] else None,
            "edge": label_table_to_compact_json(q_ext["edge"]) if q_ext["edge"] else None,
        } if query_graph else None,
        "native_profile": {
            "native_profile_compatible": not all_viols,
            "violations": all_viols,
        },
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if len(manifest_bytes) > limits.max_metadata_bytes:
        fail(f"Manifest size {len(manifest_bytes)} exceeds max_metadata_bytes={limits.max_metadata_bytes}")

    # Concurrent-safe, symlink-safe staged publication (R1-F06):
    # 1) Stage inside invocation-unique temp dir.
    # 2) Acquire exclusive .rf40-register.lock (O_CREAT|O_EXCL).
    # 3) Re-verify inside lock that codec.json/manifest.json/.rf40-managed do not exist, then rename cleanly.
    if os.path.islink(output_dir):
        fail(f"Refusing symlink registered output directory: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=".rf40-regstage-", dir=output_dir))
    try:
        st_codec = stage_dir / "codec.json"
        st_managed = stage_dir / ".rf40-managed"
        st_manifest = stage_dir / "manifest.json"
        write_bytes_hashed(st_codec, codec_bytes)
        write_bytes_hashed(st_managed, b'{"schema":"rf40-managed-v1","kind":"registered_native_dataset"}\n')
        write_bytes_hashed(st_manifest, manifest_bytes)

        lock_path = output_dir / ".rf40-register.lock"
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        except FileExistsError:
            fail(f"Concurrent registration lock active at {lock_path}; refusing conflicting overwrite")
        try:
            for req_name in ("manifest.json", "codec.json", ".rf40-managed"):
                if os.path.lexists(output_dir / req_name):
                    fail(f"Output already exists ({req_name}); refusing to overwrite registered dataset at {output_dir}")
            st_codec.replace(output_dir / "codec.json")
            st_managed.replace(output_dir / ".rf40-managed")
            st_manifest.replace(output_dir / "manifest.json")
        finally:
            if lock_path.exists():
                lock_path.unlink()
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)

    return {
        "mode": "register-dataset",
        "dataset_id": ds_id,
        "output_directory": str(output_dir),
        "codec_path": str(output_dir / "codec.json"),
        "manifest_path": str(output_dir / "manifest.json"),
        "preserve_numeric_codes": True,
        "sha256": manifest["file_sha256"],
        "counts": manifest["counts"],
        "native_profile": manifest["native_profile"],
    }
