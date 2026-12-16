"""
Dataset-Level Stable Typed Codec & Metadata Schema Support (Issue #40).

Provides:
- Separate namespaces: data_vertex, query_vertex, vertex_label, edge_label
- Typed label separation: ("int", v) vs ("str", s), no implicit Unicode normalization
- Identity fast paths for dense 0..N-1 vertex IDs and optionally nonnegative int labels
- Immutable dataset-level codec snapshots (rf40-codec-v1) with:
  * Query-Local Ephemeral Extension (order-independent, concurrency-safe across Q/k)
  * Explicit Append-Only Versioned Codec Extension (codec_version++, parent sha256)
- Backward-compatible legacy v1 (if2-step2.2-v1) & compact v2 (rf40-meta-v2) codecs.
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
from typing import Any

UINT32_MAX = (1 << 32) - 1
INT64_MIN, INT64_MAX = -(1 << 63), (1 << 63) - 1
MAX_NATIVE_COUNT = UINT32_MAX - 2
MAX_NATIVE_EDGES = UINT32_MAX // 2
MAX_NATIVE_INT64 = INT64_MAX

Label = int | str


class ConversionError(ValueError):
    """An invalid/ambiguous input, codec incompatibility, or unsafe output operation."""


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


def typed_key(value: Label) -> tuple[str, Label]:
    return ("int", value) if type(value) is int else ("str", value)


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")


def sha256_hex(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def check_capacity(vertices: int, edges: int) -> None:
    if vertices > MAX_NATIVE_COUNT:
        fail("Vertex/label count exceeds reserved-safe native uint32 capacity")
    if edges > MAX_NATIVE_EDGES:
        fail("Undirected edge count exceeds native uint32 CSR capacity (2*E)")


def _check_digest(value: Any, context: str) -> str:
    if type(value) is not str or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        fail(f"{context}: expected lowercase SHA-256 hex digest")
    return value


def _exact_keys(value: Any, keys: tuple[str, ...], context: str) -> dict:
    value = obj(value, context)
    if set(value) != set(keys):
        fail(f"{context}: expected exactly fields {', '.join(keys)}")
    return value


def _codec_unique_pairs(pairs: list[tuple[str, Any]]) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            fail(f"codec.json: duplicate JSON key {k!r}")
        out[k] = v
    return out


def _codec_finite_float(text: str) -> float:
    val = float(text)
    if not math.isfinite(val):
        fail("codec.json: non-finite number is forbidden")
    return val


def load_json_strict_codec(text: str, context: str = "codec.json") -> Any:
    try:
        return json.loads(
            text,
            object_pairs_hook=_codec_unique_pairs,
            parse_float=_codec_finite_float,
            parse_constant=lambda tok: fail(f"{context}: invalid JSON constant {tok}"),
        )
    except json.JSONDecodeError as exc:
        fail(f"{context}: invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}")


@dataclass(frozen=True, slots=True)
class IdMap:
    """Memory-efficient bidirectional vertex ID mapping (identity fast-path aware)."""
    is_identity: bool
    count: int
    # When not identity: ext_by_dense is sorted external IDs so index == dense_id
    ext_by_dense: list[int] | None = None
    dense_by_ext: dict[int, int] | None = None
    raw_identity_sparse: bool = False

    @classmethod
    def from_external_ids(cls, external_ids_iter, *, raw_identity: bool = False) -> "IdMap":
        ext_sorted = sorted(external_ids_iter)
        n = len(ext_sorted)
        if ext_sorted and ext_sorted[0] == 0 and ext_sorted[-1] == n - 1:
            return cls(is_identity=True, count=n, raw_identity_sparse=False)
        if n == 0:
            return cls(is_identity=True, count=0, raw_identity_sparse=False)
        if raw_identity:
            return cls(is_identity=False, count=n, ext_by_dense=ext_sorted, dense_by_ext=None, raw_identity_sparse=True)
        dmap = {ext: idx for idx, ext in enumerate(ext_sorted)}
        return cls(is_identity=False, count=n, ext_by_dense=ext_sorted, dense_by_ext=dmap, raw_identity_sparse=False)

    def contains_external(self, ext_id: int) -> bool:
        if self.is_identity:
            return 0 <= ext_id < self.count
        if self.raw_identity_sparse:
            assert self.ext_by_dense is not None
            idx = bisect_left(self.ext_by_dense, ext_id)
            return idx < len(self.ext_by_dense) and self.ext_by_dense[idx] == ext_id
        assert self.dense_by_ext is not None
        return ext_id in self.dense_by_ext

    def to_dense(self, ext_id: int) -> int:
        if self.is_identity:
            if not (0 <= ext_id < self.count):
                fail(f"Vertex ID {ext_id} is outside dataset identity universe 0..{self.count - 1}")
            return ext_id
        if self.raw_identity_sparse:
            if not self.contains_external(ext_id):
                fail(f"Vertex ID {ext_id} is outside raw_identity_sparse universe")
            return ext_id
        assert self.dense_by_ext is not None
        if ext_id not in self.dense_by_ext:
            fail(f"Vertex ID {ext_id} is outside dataset explicit_list universe")
        return self.dense_by_ext[ext_id]

    def to_external(self, dense_id: int) -> int:
        if self.is_identity:
            return dense_id
        if self.raw_identity_sparse:
            return dense_id
        assert self.ext_by_dense is not None
        return self.ext_by_dense[dense_id]

    def to_compact_json(self) -> dict[str, Any]:
        if self.is_identity:
            return {"kind": "identity", "count": self.count}
        assert self.ext_by_dense is not None
        if self.raw_identity_sparse:
            return {"kind": "raw_identity_sparse", "vertex_ids": self.ext_by_dense}
        return {"kind": "explicit_list", "external_ids": self.ext_by_dense}

    def to_legacy_v1_json(self) -> dict[str, Any]:
        if self.is_identity:
            fwd = [{"external_id": i, "dense_id": i} for i in range(self.count)]
            return {"forward": fwd, "inverse": fwd}
        assert self.ext_by_dense is not None
        fwd_pairs = sorted((ext, d) for d, ext in enumerate(self.ext_by_dense))
        inv_pairs = [(ext, d) for d, ext in enumerate(self.ext_by_dense)]
        return {
            "forward": [{"external_id": ext, "dense_id": d} for ext, d in fwd_pairs],
            "inverse": [{"dense_id": d, "external_id": ext} for ext, d in inv_pairs],
        }


def decode_id_map(raw: Any, context: str, *, require_v1_strict: bool = False) -> dict[int, int]:
    """Decodes either legacy v1 {forward, inverse} or v2 {kind: identity|explicit_list} to {dense: external}."""
    m = obj(raw, context)
    if "kind" in m and not require_v1_strict:
        kind = m["kind"]
        if kind == "identity":
            _exact_keys(m, ("kind", "count"), context)
            count = integer(m["count"], f"{context}.count")
            if not 0 <= count <= MAX_NATIVE_COUNT:
                fail(f"{context}: identity count outside native range")
            return {i: i for i in range(count)}
        if kind == "explicit_list":
            _exact_keys(m, ("kind", "external_ids"), context)
            ext_list = arr(m["external_ids"], f"{context}.external_ids")
            check_capacity(len(ext_list), 0)
            seen = set()
            out: dict[int, int] = {}
            for dense, ext in enumerate(ext_list):
                val = integer(ext, f"{context}.external_ids[{dense}]")
                if val in seen:
                    fail(f"{context}: duplicate external_id {val}")
                seen.add(val)
                out[dense] = val
            return out
        if kind == "raw_identity_sparse":
            _exact_keys(m, ("kind", "vertex_ids"), context)
            vids_list = arr(m["vertex_ids"], f"{context}.vertex_ids")
            check_capacity(len(vids_list), 0)
            out = {}
            for idx, vid in enumerate(vids_list):
                val = integer(vid, f"{context}.vertex_ids[{idx}]")
                if not INT64_MIN <= val <= INT64_MAX:
                    fail(f"{context}: raw vertex ID outside int64 range")
                if val in out:
                    fail(f"{context}: duplicate raw vertex_id {val}")
                out[val] = val
            return out
        fail(f"{context}: unsupported id_mapping kind {kind!r}")

    # Legacy v1 format
    _exact_keys(m, ("forward", "inverse"), context)
    views = []
    for direction in ("forward", "inverse"):
        ext_to_dense = {}
        seen_dense = set()
        for record in arr(m[direction], f"{context}.{direction}"):
            rec = _exact_keys(record, ("external_id", "dense_id"), f"{context}.entry")
            external = integer(rec["external_id"], f"{context}.external_id")
            dense = integer(rec["dense_id"], f"{context}.dense_id")
            if not 0 <= dense < MAX_NATIVE_COUNT:
                fail(f"{context}: dense ID outside native range")
            if external in ext_to_dense or dense in seen_dense:
                fail(f"{context}: ID mapping is not a bijection")
            ext_to_dense[external] = dense
            seen_dense.add(dense)
        views.append(ext_to_dense)
    if views[0] != views[1]:
        fail(f"{context}: forward/inverse ID mappings disagree")
    if set(views[0].values()) != set(range(len(views[0]))):
        fail(f"{context}: dense IDs must cover 0..N-1 without gaps")
    return {dense: ext for ext, dense in views[0].items()}


def _assign_label_codes(values: set[tuple[str, Label]], preserve_numeric: bool = False) -> dict[tuple[str, Label], int]:
    """Assigns bijective integer codes for a single typed label namespace."""
    sorted_vals = sorted(values)
    check_capacity(len(sorted_vals), 0)
    if preserve_numeric and sorted_vals and all(
        t == "int" and 0 <= v <= MAX_NATIVE_COUNT for t, v in sorted_vals
    ):
        # Preserve native nonnegative int values directly without unnecessary renumbering
        return {tk: tk[1] for tk in sorted_vals}
    return {tk: idx for idx, tk in enumerate(sorted_vals)}


def label_table_to_compact_json(mapping: dict[tuple[str, Label], int]) -> dict[str, Any]:
    entries = [
        [code, tk[0], tk[1]]
        for tk, code in sorted(mapping.items(), key=lambda item: item[1])
    ]
    return {"kind": "compact_table", "entries": entries}


def decode_label_table(raw: Any, context: str, require_contiguous: bool = False) -> dict[int, Label]:
    """Decodes either legacy v1 {forward, inverse} or compact v2 {kind: compact_table} into {code: Label}."""
    m = obj(raw, context)
    if "kind" in m:
        _exact_keys(m, ("kind", "entries"), context)
        if m["kind"] != "compact_table":
            fail(f"{context}: unsupported label mapping kind {m['kind']!r}")
        inv: dict[int, Label] = {}
        seen_typed: set[tuple[str, Label]] = set()
        for idx, rec in enumerate(arr(m["entries"], f"{context}.entries")):
            row = arr(rec, f"{context}.entries[{idx}]")
            if len(row) != 3:
                fail(f"{context}.entries[{idx}]: expected [code, type, value]")
            code = integer(row[0], f"{context}.code")
            tag = row[1]
            val = label(row[2], f"{context}.value")
            if not 0 <= code <= MAX_NATIVE_COUNT:
                fail(f"{context}: label code outside native uint32 range")
            tk = typed_key(val)
            if tag not in ("int", "str") or tag != tk[0]:
                fail(f"{context}: label type tag {tag!r} disagrees with value {val!r}")
            if code in inv or tk in seen_typed:
                fail(f"{context}: label mapping is not a typed bijection")
            inv[code] = val
            seen_typed.add(tk)
        if require_contiguous and inv and set(inv) != set(range(len(inv))):
            fail(f"{context}: label codes must cover 0..N-1 without gaps")
        return inv

    # Legacy v1 format
    _exact_keys(m, ("forward", "inverse"), context)
    views = []
    for direction in ("forward", "inverse"):
        typed_to_code: dict[tuple[str, Label], int] = {}
        used_codes: set[int] = set()
        for record in arr(m[direction], f"{context}.{direction}"):
            rec = _exact_keys(record, ("type", "value", "code"), f"{context}.entry")
            tag = rec["type"]
            val = label(rec["value"], f"{context}.value")
            tk = typed_key(val)
            if tag not in ("int", "str") or tag != tk[0]:
                fail(f"{context}: label type tag does not match value")
            code = integer(rec["code"], f"{context}.code")
            if not 0 <= code < MAX_NATIVE_COUNT:
                fail(f"{context}: label code outside native range")
            if tk in typed_to_code or code in used_codes:
                fail(f"{context}: label mapping is not a typed bijection")
            typed_to_code[tk] = code
            used_codes.add(code)
        views.append(typed_to_code)
    if views[0] != views[1]:
        fail(f"{context}: forward/inverse label mappings disagree")
    if set(views[0].values()) != set(range(len(views[0]))):
        fail(f"{context}: label codes must cover 0..N-1 without gaps")
    return {code: tk[1] for tk, code in views[0].items()}


@dataclass
class DatasetCodec:
    """
    Dataset-level immutable snapshot codec (rf40-codec-v1).
    Data vertex IDs and data+stream label namespaces are completely decoupled from Q.
    `numeric_preserved=True` means strict numeric identity (`type(val) is int and code == val`)
    across ALL labels in the snapshot. Mixed append-only extensions preserve earlier numeric
    codes (`numeric_prefix_preserved=True`) and set `numeric_preserved=False`.
    """
    dataset_id: str
    codec_version: int
    data_vertex_mapping: IdMap
    vertex_labels: dict[tuple[str, Label], int]
    edge_labels: dict[tuple[str, Label], int]
    numeric_preserved: bool = False
    numeric_prefix_preserved: bool = False
    parent_codec_sha256: str | None = None
    codec_sha256: str = ""

    def next_vertex_code(self) -> int:
        return (max(self.vertex_labels.values()) + 1) if self.vertex_labels else 0

    def next_edge_code(self) -> int:
        return (max(self.edge_labels.values()) + 1) if self.edge_labels else 0

    def resolve_query_labels(
        self, q_v_labels: set[tuple[str, Label]], q_e_labels: set[tuple[str, Label]]
    ) -> tuple[dict[tuple[str, Label], int], dict[tuple[str, Label], int], dict[str, dict[tuple[str, Label], int]]]:
        """
        Resolves query labels WITHOUT mutating or renumbering base codec!
        Returns (full_v_map, full_e_map, query_local_extensions).
        Extension assignment is 100% deterministic and independent of other queries.
        """
        full_v = dict(self.vertex_labels)
        full_e = dict(self.edge_labels)
        ext_v: dict[tuple[str, Label], int] = {}
        ext_e: dict[tuple[str, Label], int] = {}

        preserve_prefix = self.numeric_preserved or self.numeric_prefix_preserved

        cur_v = self.next_vertex_code()
        for tk in sorted(q_v_labels):
            if tk not in full_v:
                if preserve_prefix and tk[0] == "int" and 0 <= tk[1] <= MAX_NATIVE_COUNT and tk[1] not in set(full_v.values()):
                    code = tk[1]
                else:
                    code = max(cur_v, (max(full_v.values()) + 1) if full_v else 0)
                    cur_v = code + 1
                check_capacity(code + 1, 0)
                full_v[tk] = code
                ext_v[tk] = code

        cur_e = self.next_edge_code()
        for tk in sorted(q_e_labels):
            if tk not in full_e:
                if preserve_prefix and tk[0] == "int" and 0 <= tk[1] <= MAX_NATIVE_COUNT and tk[1] not in set(full_e.values()):
                    code = tk[1]
                else:
                    code = max(cur_e, (max(full_e.values()) + 1) if full_e else 0)
                    cur_e = code + 1
                check_capacity(code + 1, 0)
                full_e[tk] = code
                ext_e[tk] = code

        return full_v, full_e, {"vertex": ext_v, "edge": ext_e}

    def extend_append_only(
        self, new_v_labels: set[tuple[str, Label]], new_e_labels: set[tuple[str, Label]]
    ) -> "DatasetCodec":
        """
        Creates a NEW immutable codec snapshot (version + 1) preserving ALL prior codes verbatim
        and appending new labels deterministically at the tail (R1-F03).
        """
        v_map = dict(self.vertex_labels)
        e_map = dict(self.edge_labels)
        changed = False
        preserve_prefix = self.numeric_preserved or self.numeric_prefix_preserved

        used_v = set(v_map.values())
        cur_v = (max(used_v) + 1) if used_v else 0
        for tk in sorted(new_v_labels):
            if tk not in v_map:
                changed = True
                if preserve_prefix and tk[0] == "int" and 0 <= tk[1] <= MAX_NATIVE_COUNT and tk[1] not in used_v:
                    code = tk[1]
                else:
                    while cur_v in used_v:
                        cur_v += 1
                    code = cur_v
                    cur_v += 1
                check_capacity(code + 1, 0)
                v_map[tk] = code
                used_v.add(code)

        used_e = set(e_map.values())
        cur_e = (max(used_e) + 1) if used_e else 0
        for tk in sorted(new_e_labels):
            if tk not in e_map:
                changed = True
                if preserve_prefix and tk[0] == "int" and 0 <= tk[1] <= MAX_NATIVE_COUNT and tk[1] not in used_e:
                    code = tk[1]
                else:
                    while cur_e in used_e:
                        cur_e += 1
                    code = cur_e
                    cur_e += 1
                check_capacity(code + 1, 0)
                e_map[tk] = code
                used_e.add(code)

        if not changed:
            return self

        all_v_num = all(t == "int" and 0 <= val <= MAX_NATIVE_COUNT and code == val for (t, val), code in v_map.items())
        all_e_num = all(t == "int" and 0 <= val <= MAX_NATIVE_COUNT and code == val for (t, val), code in e_map.items())
        still_pure_numeric = bool((self.numeric_preserved or (not self.vertex_labels and not self.edge_labels)) and all_v_num and all_e_num)
        prefix_kept = bool(preserve_prefix and not still_pure_numeric)

        extended = DatasetCodec(
            dataset_id=self.dataset_id,
            codec_version=self.codec_version + 1,
            data_vertex_mapping=self.data_vertex_mapping,
            vertex_labels=v_map,
            edge_labels=e_map,
            numeric_preserved=still_pure_numeric,
            numeric_prefix_preserved=prefix_kept,
            parent_codec_sha256=self.codec_sha256 or self.compute_sha256(),
        )
        extended.codec_sha256 = extended.compute_sha256()
        return extended

    def to_dict(self) -> dict[str, Any]:
        doc: dict[str, Any] = {
            "codec_schema": "rf40-codec-v1",
            "dataset_id": self.dataset_id,
            "codec_version": self.codec_version,
            "numeric_preserved": self.numeric_preserved,
            "data_vertex_mapping": self.data_vertex_mapping.to_compact_json(),
            "vertex_label_mapping": label_table_to_compact_json(self.vertex_labels),
            "edge_label_mapping": label_table_to_compact_json(self.edge_labels),
        }
        if self.numeric_prefix_preserved:
            doc["numeric_prefix_preserved"] = True
        if self.parent_codec_sha256 is not None:
            doc["parent_codec_sha256"] = self.parent_codec_sha256
        return doc

    def compute_sha256(self) -> str:
        return sha256_hex(canonical_bytes(self.to_dict()))

    @classmethod
    def build_from_data_and_stream(
        cls,
        dataset_id: str,
        data_ext_ids_iter,
        data_v_labels: set[tuple[str, Label]],
        data_and_stream_e_labels: set[tuple[str, Label]],
        preserve_numeric: bool = False,
    ) -> "DatasetCodec":
        id_map = IdMap.from_external_ids(data_ext_ids_iter)
        v_map = _assign_label_codes(data_v_labels, preserve_numeric=preserve_numeric)
        e_map = _assign_label_codes(data_and_stream_e_labels, preserve_numeric=preserve_numeric)
        all_v_num = not data_v_labels or all(t == "int" and 0 <= v <= MAX_NATIVE_COUNT for t, v in data_v_labels)
        all_e_num = not data_and_stream_e_labels or all(t == "int" and 0 <= v <= MAX_NATIVE_COUNT for t, v in data_and_stream_e_labels)
        c = cls(
            dataset_id=dataset_id,
            codec_version=1,
            data_vertex_mapping=id_map,
            vertex_labels=v_map,
            edge_labels=e_map,
            numeric_preserved=bool(preserve_numeric and all_v_num and all_e_num),
            numeric_prefix_preserved=bool(preserve_numeric and not (all_v_num and all_e_num)),
        )
        c.codec_sha256 = c.compute_sha256()
        return c

    @classmethod
    def build_raw_identity(
        cls,
        dataset_id: str,
        data_ext_ids_iter,
        data_v_labels: set[int],
        data_and_stream_e_labels: set[int],
    ) -> "DatasetCodec":
        """
        Strict identity codec for by-reference raw .graph / .update registration (RF40-F01/F02).
        Never remaps raw text label values: all observed labels MUST fit [0, MAX_NATIVE_COUNT].
        """
        id_map = IdMap.from_external_ids(data_ext_ids_iter, raw_identity=True)
        for scope, s_set in (("vertex", data_v_labels), ("edge_and_stream", data_and_stream_e_labels)):
            for x in sorted(s_set):
                val = integer(x, f"raw {scope} label")
                if val < 0:
                    fail(f"Raw by-reference registration rejects negative {scope} label {val}")
                if val > MAX_NATIVE_COUNT:
                    fail(f"Raw by-reference registration rejects reserved/overflow {scope} label {val} > {MAX_NATIVE_COUNT}")
        v_map = {("int", x): x for x in sorted(data_v_labels)}
        e_map = {("int", x): x for x in sorted(data_and_stream_e_labels)}
        c = cls(
            dataset_id=dataset_id,
            codec_version=1,
            data_vertex_mapping=id_map,
            vertex_labels=v_map,
            edge_labels=e_map,
            numeric_preserved=True,
        )
        c.codec_sha256 = c.compute_sha256()
        return c

    @classmethod
    def from_json_file(cls, path: Path, *, max_bytes: int | None = None) -> "DatasetCodec":
        if not path.exists() or not path.is_file():
            fail(f"Codec file does not exist or is not a regular file: {path}")
        if max_bytes is not None and path.stat().st_size > max_bytes:
            fail(f"Codec file size {path.stat().st_size} exceeds limit {max_bytes}")
        raw_bytes = path.read_bytes()
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            fail(f"codec.json: invalid UTF-8: {exc}")
        doc = obj(load_json_strict_codec(text, str(path.name)), "codec")
        allowed_keys = {
            "codec_schema", "dataset_id", "codec_version", "numeric_preserved",
            "numeric_prefix_preserved", "data_vertex_mapping",
            "vertex_label_mapping", "edge_label_mapping", "parent_codec_sha256",
        }
        unknown = set(doc) - allowed_keys
        if unknown:
            fail(f"codec.json: unknown field(s): {sorted(unknown)}")
        required(doc, ("codec_schema", "dataset_id", "codec_version", "numeric_preserved",
                       "data_vertex_mapping", "vertex_label_mapping", "edge_label_mapping"), "codec")
        if doc["codec_schema"] != "rf40-codec-v1":
            fail(f"Unsupported codec_schema: {doc['codec_schema']!r}")
        ds_id = doc["dataset_id"]
        if type(ds_id) is not str or not ds_id:
            fail("codec.dataset_id must be a non-empty string")
        ver = integer(doc["codec_version"], "codec.codec_version")
        if ver < 1:
            fail(f"codec.codec_version must be >= 1, got {ver}")
        num_pres = doc["numeric_preserved"]
        if type(num_pres) is not bool:
            fail("codec.numeric_preserved must be boolean")
        prefix_pres = doc.get("numeric_prefix_preserved", False)
        if type(prefix_pres) is not bool:
            fail("codec.numeric_prefix_preserved must be boolean")
        parent_sha = doc.get("parent_codec_sha256")
        if ver > 1:
            if parent_sha is None:
                fail("codec.json: codec_version > 1 requires parent_codec_sha256")
            _check_digest(parent_sha, "codec.parent_codec_sha256")
        elif parent_sha is not None:
            _check_digest(parent_sha, "codec.parent_codec_sha256")

        inv_ids = decode_id_map(doc["data_vertex_mapping"], "codec.data_vertex_mapping")
        id_kind = doc["data_vertex_mapping"].get("kind")
        if id_kind == "raw_identity_sparse":
            id_map = IdMap(
                is_identity=False,
                count=len(inv_ids),
                ext_by_dense=sorted(inv_ids.keys()),
                dense_by_ext=None,
                raw_identity_sparse=True,
            )
        else:
            ext_list = [inv_ids[d] for d in range(len(inv_ids))]
            is_ident = (ext_list == list(range(len(inv_ids))))
            id_map = IdMap(
                is_identity=is_ident,
                count=len(inv_ids),
                ext_by_dense=None if is_ident else ext_list,
                dense_by_ext=None if is_ident else {ext: d for d, ext in enumerate(ext_list)},
                raw_identity_sparse=False,
            )

        v_inv = decode_label_table(doc["vertex_label_mapping"], "codec.vertex_label_mapping")
        e_inv = decode_label_table(doc["edge_label_mapping"], "codec.edge_label_mapping")
        if num_pres:
            for sname, tbl in (("vertex", v_inv), ("edge", e_inv)):
                for code, val in tbl.items():
                    if type(val) is not int or val != code:
                        fail(f"codec.json: numeric_preserved=true contradicts {sname} mapping code={code} -> {val!r}")

        c = cls(
            dataset_id=ds_id,
            codec_version=ver,
            data_vertex_mapping=id_map,
            vertex_labels={typed_key(val): code for code, val in v_inv.items()},
            edge_labels={typed_key(val): code for code, val in e_inv.items()},
            numeric_preserved=num_pres,
            numeric_prefix_preserved=prefix_pres,
            parent_codec_sha256=parent_sha,
        )
        c.codec_sha256 = c.compute_sha256()
        return c

    def write_exclusive_new_or_verify(self, path: Path, *, max_bytes: int | None = None) -> str:
        """
        Writes codec atomically if nonexistent, or verifies exact equality with existing snapshot.
        Uses exclusive file lock / O_CREAT|O_EXCL to prevent concurrent corruption.
        """
        if path.is_symlink():
            fail(f"Refusing symlink codec target: {path}")
        content = self.serialize_json_bytes()
        if max_bytes is not None and len(content) > max_bytes:
            fail(f"Codec size {len(content)} bytes exceeds max_metadata_bytes={max_bytes}")
        digest = sha256_hex(content)
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = path.with_suffix(path.suffix + ".lock")
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        except FileExistsError:
            fail(f"Concurrent codec lock active at {lock_path}; refusing unsafe mutation")
        try:
            if os.path.lexists(path):
                if path.is_symlink() or not path.is_file():
                    fail(f"Refusing non-regular codec target: {path}")
                existing = DatasetCodec.from_json_file(path, max_bytes=max_bytes)
                if existing.compute_sha256() != self.compute_sha256():
                    fail(
                        f"Frozen codec snapshot mismatch at {path} (v{existing.codec_version} vs v{self.codec_version}); "
                        "create an explicit version bump file instead of overwriting"
                    )
                return sha256_hex(path.read_bytes())
            fd_tmp, tmp_name = tempfile.mkstemp(prefix=".rf40-codec-", dir=path.parent)
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd_tmp, "wb") as handle:
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
                tmp_path.replace(path)
            except Exception:
                if tmp_path.exists():
                    tmp_path.unlink()
                raise
            return digest
        finally:
            if lock_path.exists():
                lock_path.unlink()

    def serialize_json_bytes(self) -> bytes:
        if len(self.data_vertex_mapping.ext_by_dense or ()) > 10000:
            txt = json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
        else:
            txt = json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
        return txt.encode("utf-8")
