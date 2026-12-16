"""
Streaming I/O, Pre-Admission Guards & Crash-Safe Output Publication (Issue #40).

Addresses CV-05 and CV-09:
- Pre-admission checks on input size, available disk space, line lengths, and record/graph bounds
- Streaming JSONL case selection with incremental SHA-256 (avoids retaining full file in RAM)
- Streaming buffered writer for data.graph / query.graph / stream.update with incremental SHA-256
- Owned-directory staging & metadata-last publication barrier
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any, Callable

from converter_codec import ConversionError, arr, canonical_bytes, fail, integer, obj, sha256_hex

DEFAULT_MAX_INPUT_BYTES = 512 * 1024 * 1024      # 512 MiB
DEFAULT_MAX_LINE_BYTES = 256 * 1024 * 1024       # 256 MiB per single JSON/JSONL line
DEFAULT_MAX_VERTICES = 20_000_000
DEFAULT_MAX_EDGES = 100_000_000
DEFAULT_MAX_UPDATES = 20_000_000
DEFAULT_MAX_QUERY_VERTICES = 256                 # Guards O(V^3) Stoer-Wagner preprocessing
DEFAULT_MAX_METADATA_BYTES = 512 * 1024 * 1024
READ_CHUNK_BYTES = 1024 * 1024


@dataclass(frozen=True, slots=True)
class ResourceLimits:
    max_input_bytes: int = DEFAULT_MAX_INPUT_BYTES
    max_line_bytes: int = DEFAULT_MAX_LINE_BYTES
    max_vertices: int = DEFAULT_MAX_VERTICES
    max_edges: int = DEFAULT_MAX_EDGES
    max_updates: int = DEFAULT_MAX_UPDATES
    max_query_vertices: int = DEFAULT_MAX_QUERY_VERTICES
    max_metadata_bytes: int = DEFAULT_MAX_METADATA_BYTES
    min_free_disk_bytes: int = 32 * 1024 * 1024  # Conservative disk floor before staging

    def __post_init__(self) -> None:
        for fname in (
            "max_input_bytes", "max_line_bytes", "max_vertices", "max_edges",
            "max_updates", "max_query_vertices", "max_metadata_bytes", "min_free_disk_bytes",
        ):
            val = getattr(self, fname)
            if type(val) is not int or val <= 0:
                fail(f"Resource limit {fname} must be a positive integer, got {val!r}")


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


def load_json_strict(text: str, context: str = "input") -> Any:
    try:
        return json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_float=_finite_float,
            parse_constant=lambda token: fail(f"JSON: invalid constant {token}"),
        )
    except json.JSONDecodeError as exc:
        fail(f"{context}: invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}")


def pre_admit_input_file(path: Path, limits: ResourceLimits) -> int:
    if not path.exists() or not path.is_file():
        fail(f"Input file does not exist or is not a regular file: {path}")
    size = path.stat().st_size
    if size > limits.max_input_bytes:
        fail(f"Input size {size} bytes exceeds resource admission limit {limits.max_input_bytes} bytes")
    return size


def check_disk_headroom(output_dir: Path, required_bytes: int, limits: ResourceLimits) -> None:
    target = output_dir
    while not target.exists() and target.parent != target:
        target = target.parent
    usage = shutil.disk_usage(target)
    floor = max(limits.min_free_disk_bytes, required_bytes)
    if usage.free < floor:
        fail(f"Insufficient disk space at {target}: free={usage.free} bytes < required={floor} bytes")


def iter_bounded_lines(fb, max_line_bytes: int, max_total_bytes: int, chunk_size: int = 65536):
    """
    Bounded binary line reader (RF40-F06): reads fixed-size chunks instead of unbounded
    readline() so an adversarial file without newlines cannot exhaust RAM before limit check.
    Yields (lineno, raw_line_bytes).
    """
    buf = bytearray()
    total_bytes = 0
    lineno = 0
    while True:
        chunk = fb.read(chunk_size)
        if not chunk:
            if buf:
                lineno += 1
                yield lineno, bytes(buf)
                buf.clear()
            break
        total_bytes += len(chunk)
        if total_bytes > max_total_bytes:
            fail(f"Input stream exceeded max_input_bytes={max_total_bytes}")
        start = 0
        while True:
            nl = chunk.find(b"\n", start)
            if nl == -1:
                rem = chunk[start:]
                if len(buf) + len(rem) > max_line_bytes:
                    fail(f"Input line exceeded max_line_bytes={max_line_bytes} before newline")
                buf.extend(rem)
                break
            piece = chunk[start:nl + 1]
            if len(buf) + len(piece) > max_line_bytes:
                fail(f"Input line {lineno + 1} length exceeds max_line_bytes={max_line_bytes}")
            lineno += 1
            if buf:
                buf.extend(piece)
                yield lineno, bytes(buf)
                buf.clear()
            else:
                yield lineno, piece
            start = nl + 1


def stream_select_jsonl(
    path: Path,
    case_id: str | None,
    case_index: int | None,
    limits: ResourceLimits,
) -> tuple[dict, dict, str, int, dict]:
    """
    Streams a .jsonl file line-by-line computing raw input SHA-256 without keeping all records.
    Detects duplicate case_id matches and malformed JSON on every non-blank line.
    Returns (selected_raw_dict, selection_provenance, raw_sha256, raw_size_bytes, container_meta).
    """
    if case_index is not None and case_index < 0:
        fail(f"--case-index out of range: {case_index}")
    hasher = hashlib.sha256()
    total_bytes = 0
    total_records = 0
    selected_raw: dict | None = None
    selected_prov: dict | None = None
    matched_count = 0

    with path.open("rb") as fb:
        for phys_lineno, raw_line in iter_bounded_lines(fb, limits.max_line_bytes, limits.max_input_bytes):
            hasher.update(raw_line)
            total_bytes += len(raw_line)
            if phys_lineno == 1 and raw_line.startswith(b"\xef\xbb\xbf"):
                raw_line = raw_line[3:]
            if not raw_line.strip():
                continue
            try:
                line_text = raw_line.decode("utf-8")
            except UnicodeDecodeError as exc:
                fail(f"Input must be UTF-8 (line {phys_lineno}): {exc}")
            rec = obj(load_json_strict(line_text, f"JSONL physical line {phys_lineno}"), "case")

            if case_index is not None:
                if total_records == case_index:
                    selected_raw = rec
                    selected_prov = {"record_index": total_records, "physical_line_number": phys_lineno}
            elif case_id is not None:
                if str(rec.get("case")) == case_id:
                    matched_count += 1
                    if matched_count > 1:
                        fail(f"--case-id {case_id!r}: duplicate matches found (>1)")
                    selected_raw = rec
                    selected_prov = {"record_index": total_records, "physical_line_number": phys_lineno}
            else:
                if total_records == 0:
                    selected_raw = rec
                    selected_prov = {"record_index": 0, "physical_line_number": phys_lineno}
                elif total_records == 1:
                    fail("Input contains multiple cases; select exactly one with --case-id or --case-index")

            total_records += 1

    if total_records == 0:
        fail("JSONL input contains zero non-empty records")
    if case_index is not None and (selected_raw is None or case_index >= total_records):
        fail(f"--case-index out of range: 0..{total_records - 1}")
    if case_id is not None and matched_count != 1:
        fail(f"--case-id {case_id!r}: expected one match, found {matched_count}")

    assert selected_raw is not None and selected_prov is not None
    return (
        selected_raw,
        selected_prov,
        hasher.hexdigest(),
        total_bytes,
        {"kind": "jsonl", "total_records": total_records},
    )


def remove_owned_directory(path: Path, parent: Path) -> None:
    resolved, boundary = path.resolve(), parent.resolve()
    if resolved.parent != boundary or path.is_symlink():
        fail(f"Refusing cleanup outside the owned output parent: {path}")
    shutil.rmtree(path)


def write_lines_hashed(dest: Path, lines_iter, encoding: str = "ascii") -> tuple[str, int]:
    """
    Streams encoded text lines directly to disk with buffered writes + os.fsync
    while computing exact SHA-256 and byte size without building huge byte blobs in RAM.
    """
    hasher = hashlib.sha256()
    total_bytes = 0
    buf: list[str] = []
    flush_threshold = 4096
    with dest.open("xb") as handle:
        for line in lines_iter:
            buf.append(line)
            if len(buf) >= flush_threshold:
                chunk = "".join(buf).encode(encoding)
                buf.clear()
                hasher.update(chunk)
                total_bytes += len(chunk)
                handle.write(chunk)
        if buf:
            chunk = "".join(buf).encode(encoding)
            buf.clear()
            hasher.update(chunk)
            total_bytes += len(chunk)
            handle.write(chunk)
        handle.flush()
        os.fsync(handle.fileno())
    return hasher.hexdigest(), total_bytes


def write_bytes_hashed(dest: Path, content: bytes) -> tuple[str, int]:
    with dest.open("xb") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    return sha256_hex(content), len(content)


def publish_staged_bundle(
    output_dir: Path,
    destination: Path,
    stage_writer: Callable[[Path], tuple[list[str], str]],
) -> None:
    """
    Crash-safe staging & publication:
    - Stages all artifacts on the same filesystem inside `.rf40-stage-*`.
    - Exclusive `mkdir` on destination (fails if existing file, dir, or symlink).
    - Publishes graph/stream/codec files FIRST, and the completion marker file LAST (`metadata.json` or `manifest.json`).
    - On any failure, cleans up ONLY directories created by this invocation.
    """
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(destination):
        fail(f"Output already exists; refusing to overwrite: {destination}")

    staging = Path(tempfile.mkdtemp(prefix=".rf40-stage-", dir=output_dir))
    owned = False
    try:
        ordered_files, completion_marker = stage_writer(staging)
        if completion_marker in ordered_files:
            ordered_files = [f for f in ordered_files if f != completion_marker]
        destination.mkdir(exist_ok=False)
        owned = True
        for fname in ordered_files:
            (staging / fname).rename(destination / fname)
        # Barrier: completion marker published LAST so partial bundles lack marker!
        (staging / completion_marker).rename(destination / completion_marker)
    except Exception:
        if owned:
            remove_owned_directory(destination, output_dir)
        raise
    finally:
        if staging.exists():
            remove_owned_directory(staging, output_dir)
