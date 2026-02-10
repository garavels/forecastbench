"""Hashing utilities for benchmark versioning."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import orjson

from forecastbench.constants import (
    EPS,
    HISTORY_FIELDS,
    MAX_SNAPSHOT_GAP_HOURS,
    PREDICTION_OFFSET_DAYS,
    PRIMARY_METRIC,
    SPLIT_RATIOS,
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    file_path = Path(path)
    hasher = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def canonical_json_dumps(obj: Any) -> bytes:
    return orjson.dumps(obj, option=orjson.OPT_SORT_KEYS)


def benchmark_hash(
    questions_path: str | Path, snapshots_path: str | Path, splits_dir: str | Path
) -> str:
    q_path = Path(questions_path)
    s_path = Path(snapshots_path)
    split_dir = Path(splits_dir)

    components: list[bytes] = []

    components.append((sha256_file(q_path) if q_path.exists() else "MISSING").encode())
    components.append((sha256_file(s_path) if s_path.exists() else "MISSING").encode())

    for split_name in ("train.txt", "val.txt", "eval_locked.txt"):
        split_path = split_dir / split_name
        split_hash = sha256_file(split_path) if split_path.exists() else "MISSING"
        components.append(split_hash.encode())

    constant_payload = {
        "offset": PREDICTION_OFFSET_DAYS,
        "max_gap_hours": MAX_SNAPSHOT_GAP_HOURS,
        "split_ratios": SPLIT_RATIOS,
        "primary_metric": PRIMARY_METRIC,
        "eps": EPS,
        "history_fields": HISTORY_FIELDS,
    }
    components.append(canonical_json_dumps(constant_payload))

    return sha256_bytes(b"\n".join(components))
