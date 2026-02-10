"""Manifold markets ingestion for question artifacts."""

from __future__ import annotations

import csv
import gzip
import io
import json
import re
import zipfile
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import chain
from pathlib import Path
from typing import Any

import pandas as pd

from forecastbench.schemas import Question
from forecastbench.utils.hashing import canonical_json_dumps, sha256_file
from forecastbench.utils.io import write_jsonl

CONTRACT_TYPE_FIELDS = ("outcomeType", "contractType")
TITLE_FIELDS = ("question", "title")
LIQUIDITY_FIELDS = ("totalLiquidity", "liquidity")
TAGS_FIELDS = ("groupSlugs", "tags")

OUTCOME_MAP = {"YES": 1, "NO": 0}
OBJECTIVE_BLOCKLIST_PATTERNS = (
    re.compile(r"resolve(s|d)? proportion", re.IGNORECASE),
    re.compile(r"\bmy judgment\b|\bi will decide\b|\bsubjective\b", re.IGNORECASE),
)
SPACE_RE = re.compile(r"[^\S\n]+")

QUESTION_COLUMNS = [
    "id",
    "title",
    "description",
    "createdTime",
    "closeTime",
    "resolutionTime",
    "outcome",
    "liquidity",
    "tags",
]


@dataclass(frozen=True)
class IngestionResult:
    questions_path: Path
    questions_jsonl_path: Path
    manifest_path: Path
    counts: dict[str, int]


def normalize_text(value: Any) -> str:
    """Normalize text by stripping, newline normalization, and whitespace collapse."""
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    lines = [SPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def _coerce_epoch_ms(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if pd.isna(value):
            return None
        return int(value)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            return int(float(raw))
        except ValueError:
            try:
                parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                return int(parsed.timestamp() * 1000)
            except ValueError:
                return None
    return None


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if pd.isna(value):
            return None
        return float(value)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            return None
    return None


def _coerce_tags(value: Any) -> list[str]:
    if value is None:
        return []
    raw_items: list[Any]
    if isinstance(value, list):
        raw_items = value
    elif isinstance(value, tuple):
        raw_items = list(value)
    elif isinstance(value, str):
        candidate = value.strip()
        if not candidate:
            return []
        try:
            decoded = json.loads(candidate)
            if isinstance(decoded, list):
                raw_items = decoded
            else:
                raw_items = [candidate]
        except json.JSONDecodeError:
            raw_items = [x.strip() for x in candidate.split(",")]
    else:
        raw_items = [value]

    tags: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        tag = str(item).strip()
        if not tag or tag in seen:
            continue
        seen.add(tag)
        tags.append(tag)
    return tags


def _extract_first(record: dict[str, Any], candidates: Iterable[str]) -> Any:
    for field in candidates:
        if field in record:
            return record[field]
    return None


def _extract_liquidity(record: dict[str, Any]) -> tuple[float | None, bool]:
    for field in LIQUIDITY_FIELDS:
        if field in record:
            return _coerce_float(record.get(field)), True
    return None, False


def _is_subjective(description: str) -> bool:
    return any(pattern.search(description) for pattern in OBJECTIVE_BLOCKLIST_PATTERNS)


def _to_datetime(epoch_ms: int) -> datetime:
    return datetime.fromtimestamp(epoch_ms / 1000, tz=UTC)


def _iter_jsonl(file_obj: io.TextIOBase) -> Iterator[dict[str, Any]]:
    for line in file_obj:
        raw = line.strip()
        if not raw:
            continue
        value = json.loads(raw)
        if isinstance(value, dict):
            yield value


def _iter_top_level_array_objects(
    file_obj: io.TextIOBase,
    chunk_size: int = 1 << 20,
) -> Iterator[dict[str, Any]]:
    decoder = json.JSONDecoder()
    buffer = ""
    pos = 0
    while True:
        while True:
            if pos >= len(buffer):
                chunk = file_obj.read(chunk_size)
                if not chunk:
                    return
                buffer = buffer[pos:] + chunk
                pos = 0
            current = buffer[pos]
            if current.isspace() or current == ",":
                pos += 1
                continue
            break

        if pos < len(buffer) and buffer[pos] == "]":
            return

        while True:
            try:
                obj, new_pos = decoder.raw_decode(buffer, pos)
                pos = new_pos
                if isinstance(obj, dict):
                    yield obj
                break
            except json.JSONDecodeError:
                chunk = file_obj.read(chunk_size)
                if not chunk:
                    raise
                buffer = buffer[pos:] + chunk
                pos = 0


def _iter_json(file_obj: io.TextIOBase) -> Iterator[dict[str, Any]]:
    first_non_space: str | None = None
    while True:
        ch = file_obj.read(1)
        if not ch:
            return
        if ch.isspace():
            continue
        first_non_space = ch
        break

    if first_non_space == "[":
        yield from _iter_top_level_array_objects(file_obj)
        return

    payload = json.loads(first_non_space + file_obj.read())
    if isinstance(payload, list):
        for item in payload:
            if isinstance(item, dict):
                yield item
        return
    if isinstance(payload, dict):
        if "markets" in payload and isinstance(payload["markets"], list):
            for item in payload["markets"]:
                if isinstance(item, dict):
                    yield item
            return
        yield payload


def _iter_csv(file_obj: io.TextIOBase) -> Iterator[dict[str, Any]]:
    reader = csv.DictReader(file_obj)
    for row in reader:
        yield dict(row)


def _iter_parquet(path: Path) -> Iterator[dict[str, Any]]:
    frame = pd.read_parquet(path)
    for record in frame.to_dict(orient="records"):
        normalized: dict[str, Any] = {}
        for key, value in record.items():
            normalized[key] = None if pd.isna(value) else value
        yield normalized


def _iter_zip(path: Path) -> Iterator[dict[str, Any]]:
    with zipfile.ZipFile(path) as archive:
        for member in archive.namelist():
            lower = member.lower()
            with archive.open(member) as binary:
                if lower.endswith(".jsonl"):
                    text = io.TextIOWrapper(binary, encoding="utf-8")
                    yield from _iter_jsonl(text)
                elif lower.endswith(".csv"):
                    text = io.TextIOWrapper(binary, encoding="utf-8")
                    yield from _iter_csv(text)
                elif lower.endswith(".json"):
                    text = io.TextIOWrapper(binary, encoding="utf-8")
                    yield from _iter_json(text)


def iter_market_records(path: Path) -> Iterator[dict[str, Any]]:
    lower_name = path.name.lower()
    lower_suffix = path.suffix.lower()

    if lower_name.endswith(".jsonl.gz"):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            yield from _iter_jsonl(f)
        return
    if lower_suffix == ".jsonl":
        with path.open("r", encoding="utf-8") as f:
            yield from _iter_jsonl(f)
        return
    if lower_suffix == ".csv":
        with path.open("r", encoding="utf-8", newline="") as f:
            yield from _iter_csv(f)
        return
    if lower_suffix == ".json":
        with path.open("r", encoding="utf-8") as f:
            yield from _iter_json(f)
        return
    if lower_suffix == ".parquet":
        yield from _iter_parquet(path)
        return
    if lower_suffix == ".zip":
        yield from _iter_zip(path)
        return
    raise ValueError(f"Unsupported file format: {path}")


def discover_market_files(raw_path: Path) -> list[Path]:
    if raw_path.is_file():
        return [raw_path]
    if not raw_path.exists():
        raise FileNotFoundError(f"Raw path does not exist: {raw_path}")
    if not raw_path.is_dir():
        raise ValueError(f"Raw path must be a file or directory: {raw_path}")

    patterns = (
        "markets.*",
        "*contracts*.json.zip",
        "*contracts*.zip",
        "*contracts*.json",
        "*markets*.jsonl",
        "*markets*.jsonl.gz",
        "*markets*.csv",
        "*markets*.json",
        "*markets*.parquet",
        "*markets*.zip",
    )
    found: list[Path] = []
    for pattern in patterns:
        found.extend(sorted(raw_path.glob(pattern)))

    deduped = sorted(dict.fromkeys(found))
    if not deduped:
        raise FileNotFoundError(f"No market files found under {raw_path}")
    return deduped


def _empty_questions_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "id": pd.Series(dtype="string"),
            "title": pd.Series(dtype="string"),
            "description": pd.Series(dtype="string"),
            "createdTime": pd.Series(dtype="Int64"),
            "closeTime": pd.Series(dtype="Int64"),
            "resolutionTime": pd.Series(dtype="Int64"),
            "outcome": pd.Series(dtype="int64"),
            "liquidity": pd.Series(dtype="float64"),
            "tags": pd.Series(dtype="object"),
        }
    )


def ingest_manifold_markets(
    records: Iterable[dict[str, Any]],
    liquidity_min: float = 100.0,
    max_output_rows: int | None = None,
) -> tuple[pd.DataFrame, dict[str, int], bool]:
    counts: Counter[str] = Counter()
    output_rows: list[dict[str, Any]] = []
    liquidity_filter_applied = False

    for record in records:
        counts["rows_total"] += 1
        if not isinstance(record, dict):
            counts["rows_dropped_invalid_record"] += 1
            continue

        market_id = str(record.get("id", "")).strip()
        if not market_id:
            counts["rows_dropped_missing_id"] += 1
            continue

        contract_type = str(_extract_first(record, CONTRACT_TYPE_FIELDS) or "").strip().upper()
        if contract_type != "BINARY":
            counts["rows_dropped_non_binary"] += 1
            continue

        resolution = str(record.get("resolution", "")).strip().upper()
        if resolution not in OUTCOME_MAP:
            counts["rows_dropped_invalid_resolution"] += 1
            continue
        outcome = OUTCOME_MAP[resolution]

        created_time = _coerce_epoch_ms(record.get("createdTime"))
        close_time = _coerce_epoch_ms(record.get("closeTime"))
        resolution_time = _coerce_epoch_ms(record.get("resolutionTime"))
        if created_time is None or close_time is None or resolution_time is None:
            counts["rows_dropped_missing_time"] += 1
            continue
        if not (created_time <= close_time <= resolution_time):
            counts["rows_dropped_bad_time_order"] += 1
            continue

        title = normalize_text(_extract_first(record, TITLE_FIELDS))
        if not title:
            counts["rows_dropped_missing_title"] += 1
            continue

        description = normalize_text(record.get("description"))
        if _is_subjective(description):
            counts["rows_dropped_subjective"] += 1
            continue

        liquidity, has_liquidity_field = _extract_liquidity(record)
        if has_liquidity_field:
            liquidity_filter_applied = True
            if liquidity is None or liquidity < liquidity_min:
                counts["rows_dropped_low_liquidity"] += 1
                continue

        tags = _coerce_tags(_extract_first(record, TAGS_FIELDS))
        slug = str(record.get("slug", "")).strip()
        source_url = f"https://manifold.markets/{slug}" if slug else None

        question = Question(
            question_id=market_id,
            title=title,
            description=description or None,
            open_time=_to_datetime(created_time),
            close_time=_to_datetime(close_time),
            resolve_time=_to_datetime(resolution_time),
            outcome=outcome,
            tags=tags,
            source="manifold",
            source_url=source_url,
        )

        output_rows.append(
            {
                "id": question.question_id,
                "title": question.title,
                "description": question.description or "",
                "createdTime": created_time,
                "closeTime": close_time,
                "resolutionTime": resolution_time,
                "outcome": question.outcome,
                "liquidity": liquidity,
                "tags": question.tags,
            }
        )
        counts["rows_kept"] += 1

    if not output_rows:
        return _empty_questions_frame(), dict(counts), liquidity_filter_applied

    frame = pd.DataFrame(output_rows, columns=QUESTION_COLUMNS)
    frame["createdTime"] = frame["createdTime"].astype("Int64")
    frame["closeTime"] = frame["closeTime"].astype("Int64")
    frame["resolutionTime"] = frame["resolutionTime"].astype("Int64")
    frame["outcome"] = frame["outcome"].astype("int64")
    frame["liquidity"] = frame["liquidity"].astype("float64")
    frame = frame.sort_values(["resolutionTime", "id"], kind="mergesort").reset_index(
        drop=True
    )
    if max_output_rows is not None:
        if max_output_rows < 0:
            raise ValueError("max_output_rows must be >= 0")
        uncapped_rows = int(frame.shape[0])
        frame = frame.head(max_output_rows).reset_index(drop=True)
        counts["rows_dropped_by_cap"] = uncapped_rows - int(frame.shape[0])
        counts["rows_kept"] = int(frame.shape[0])
    return frame, dict(counts), liquidity_filter_applied


def _iso_now() -> str:
    return datetime.now(UTC).isoformat()


def run_manifold_markets_ingestion(
    raw: Path,
    out_dir: Path,
    liquidity_min: float = 100.0,
    max_output_rows: int | None = None,
) -> IngestionResult:
    input_files = discover_market_files(raw)
    records = chain.from_iterable(iter_market_records(input_path) for input_path in input_files)

    questions_frame, counts, liquidity_filter_applied = ingest_manifold_markets(
        records=records,
        liquidity_min=liquidity_min,
        max_output_rows=max_output_rows,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    questions_path = out_dir / "questions.parquet"
    questions_jsonl_path = out_dir / "questions.jsonl"
    manifest_path = out_dir / "manifest.markets.json"

    questions_frame.to_parquet(questions_path, index=False)
    write_jsonl(questions_jsonl_path, questions_frame.to_dict(orient="records"))

    payload = {
        "command": "ingest_manifold_markets",
        "timestamp": _iso_now(),
        "inputs": {
            "raw": str(raw),
            "files": [str(path) for path in input_files],
            "liquidity_min": liquidity_min,
            "max_output_rows": max_output_rows,
        },
        "counts": {
            **counts,
            "input_files": len(input_files),
            "output_rows": int(questions_frame.shape[0]),
        },
        "hashes": {
            "inputs": {str(path): sha256_file(path) for path in input_files},
            "outputs": {
                str(questions_path): sha256_file(questions_path),
                str(questions_jsonl_path): sha256_file(questions_jsonl_path),
            },
        },
        "liquidity_filter_applied": liquidity_filter_applied,
    }
    manifest_path.write_bytes(canonical_json_dumps(payload))

    return IngestionResult(
        questions_path=questions_path,
        questions_jsonl_path=questions_jsonl_path,
        manifest_path=manifest_path,
        counts=payload["counts"],
    )
