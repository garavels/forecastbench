from __future__ import annotations

from pathlib import Path

from forecastbench.utils.hashing import (
    benchmark_hash,
    canonical_json_dumps,
    sha256_file,
)


def test_canonical_json_dumps_stable_key_order() -> None:
    a = {"b": 1, "a": [2, 3], "nested": {"y": 1, "x": 2}}
    b = {"nested": {"x": 2, "y": 1}, "a": [2, 3], "b": 1}
    assert canonical_json_dumps(a) == canonical_json_dumps(b)


def test_sha256_file_stable(tmp_path: Path) -> None:
    p = tmp_path / "sample.txt"
    p.write_text("forecastbench\n", encoding="utf-8")
    assert sha256_file(p) == sha256_file(p)


def test_benchmark_hash_stable_for_same_inputs(tmp_path: Path) -> None:
    questions = tmp_path / "questions.parquet"
    snapshots = tmp_path / "snapshots.parquet"
    split_dir = tmp_path / "splits"
    split_dir.mkdir()

    questions.write_bytes(b"questions")
    snapshots.write_bytes(b"snapshots")
    (split_dir / "train.txt").write_text("q1\nq2\n", encoding="utf-8")
    (split_dir / "val.txt").write_text("q3\n", encoding="utf-8")
    (split_dir / "eval_locked.txt").write_text("q4\n", encoding="utf-8")

    h1 = benchmark_hash(questions, snapshots, split_dir)
    h2 = benchmark_hash(questions, snapshots, split_dir)
    assert h1 == h2
