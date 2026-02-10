"""JSONL I/O helpers."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import orjson
from pydantic import BaseModel


def _to_record(item: dict[str, Any] | BaseModel | Any) -> dict[str, Any]:
    if isinstance(item, BaseModel):
        return item.model_dump(mode="json")
    if hasattr(item, "model_dump"):
        return item.model_dump(mode="json")
    if isinstance(item, dict):
        return item
    raise TypeError(f"Unsupported JSONL record type: {type(item)!r}")


def write_jsonl(path: str | Path, iterable_of_dict_or_pydantic: Iterable[Any]) -> None:
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("wb") as f:
        for item in iterable_of_dict_or_pydantic:
            record = _to_record(item)
            f.write(orjson.dumps(record))
            f.write(b"\n")


def read_jsonl(path: str | Path) -> Iterator[dict[str, Any]]:
    file_path = Path(path)
    with file_path.open("rb") as f:
        for line in f:
            raw = line.strip()
            if not raw:
                continue
            value = orjson.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("JSONL line did not decode to an object")
            yield value
