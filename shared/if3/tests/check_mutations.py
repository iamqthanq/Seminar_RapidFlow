"""Build isolated mutations outside the source tree and check their sensitivity."""
import difflib
import json
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
original = (root / "src/result_processor.cpp").read_text()
out = Path(sys.argv[1])
out.mkdir()


def change(old, new):
    assert original.count(old) == 1, old
    return original.replace(old, new)


cases = {
    "kind_ignored": (change("static_cast<uint64_t>(kind) << 40", "UINT64_C(1) << 40"), "vector"),
    "tuple_sorted": (change("for (const int64_t id : tuple)", "auto sorted = tuple; std::sort(sorted.begin(), sorted.end());\n    for (const int64_t id : sorted)"), "vector"),
    "dropped_event": (change("    result_.sum_h1 += hashes.h1;", "    if (kind == EventKind::entered) return;\n    result_.sum_h1 += hashes.h1;"), "vector"),
    "duplicated_event": (change("result_.sum_h1 += hashes.h1;", "result_.sum_h1 += hashes.h1 + hashes.h1;"), "vector"),
    "big_endian_coordinates": (change("feed(static_cast<uint64_t>(id));", "feed(__builtin_bswap64(static_cast<uint64_t>(id)));"), "vector"),
    "key_changed": (change("0x0706050403020100ULL", "0x0706050403020101ULL"), "vector"),
    "abort_does_not_reset": (change("    state_ = State::aborted;", "    state_ = State::active;\n    active_.emplace(arity_);"), "lifecycle"),
    "partial_result_readable": (change('    if (state_ != State::finalized) throw std::logic_error("IF-3 no finalized result");', ""), "lifecycle"),
    "repeat_partition_accepted": (change("pending.erase(part.partition_id) != 1",
                                         "(pending.erase(part.partition_id), false)"), "lifecycle"),
    "missing_partition_accepted": (change('    if (!pending.empty()) throw std::invalid_argument("IF-3 missing partition");', ""), "lifecycle"),
}


def run(folder, label, argv):
    p = subprocess.run(list(map(str, argv)), capture_output=True, text=True, timeout=60)
    (folder / f"{label}.json").write_text(json.dumps(
        {"command": list(map(str, argv)), "exit": p.returncode, "stdout": p.stdout, "stderr": p.stderr}, indent=2))
    return p


def build(folder, src):
    binary = folder / "test"
    p = run(folder, "build", ["g++", "-std=c++17", "-O2", "-include", "algorithm",
                             "-I", root / "include", src, root / "tests/result_processor_test.cpp", "-o", binary])
    assert p.returncode == 0, p.stderr
    return binary


for name, (text, target) in {"positive": (original, "positive"), **cases}.items():
    folder = out / name
    folder.mkdir()
    src = folder / "variant.cpp"
    src.write_text(text)
    (folder / "mutation.diff").write_text("".join(difflib.unified_diff(
        original.splitlines(keepends=True), text.splitlines(keepends=True), "original", name)))
    binary = build(folder, src)
    if target in ("vector", "positive"):
        p = run(folder, "vectors", [sys.executable, "-B", root / "tests/check_known_answers.py", binary])
        if target == "vector":
            assert p.returncode == 1 and "AssertionError" in p.stderr, p.stderr
        else:
            assert p.returncode == 0, p.stderr
    if target in ("lifecycle", "positive"):
        p = run(folder, "unit", [binary])
        if target == "lifecycle":
            assert p.returncode == 1 and "IF-3 expected exception was not thrown" in p.stderr, p.stderr
        else:
            assert p.returncode == 0, p.stderr
    print(name, "PASS")
