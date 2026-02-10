"""Manifold bets ingestion for bettor counts and probability timelines."""

from __future__ import annotations

import csv
import gzip
import io
import json
import logging
import zipfile
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import chain, islice
from pathlib import Path
from typing import Any

import pandas as pd

from forecastbench.utils.hashing import canonical_json_dumps, sha256_file

MARKET_ID_FIELDS = ("contractId", "marketId")
PROB_AFTER_FIELDS = ("probAfter", "probabilityAfter")

BETTOR_COUNTS_COLUMNS = ["question_id", "n_unique_bettors"]
TIMELINE_COLUMNS = ["question_id", "t_ms", "p_market"]


@dataclass(frozen=True)
class BetsIngestionResult:
    bettor_counts_path: Path
    prob_timelines_path: Path | None
    manifest_path: Path
    blocker_path: Path | None
    counts: dict[str, int]


class _PrefixedTextReader:
    """Expose `read()` over a fixed prefix plus the remaining text stream."""

    def __init__(self, prefix: str, stream: io.TextIOBase):
        self._prefix = prefix
        self._stream = stream

    def read(self, size: int = -1) -> str:
        if not self._prefix:
            return self._stream.read(size)

        if size is None or size < 0:
            data = self._prefix + self._stream.read()
            self._prefix = ""
            return data

        data = self._prefix[:size]
        self._prefix = self._prefix[size:]
        remaining = size - len(data)
        if remaining > 0:
            data += self._stream.read(remaining)
        return data


def _coerce_epoch_ms(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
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
    if value is None or isinstance(value, bool):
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


def _coerce_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, (int, float)):
        if pd.isna(value):
            return None
        text = str(value).strip()
        return text or None
    text = str(value).strip()
    return text or None


def _extract_first_with_key(
    record: dict[str, Any], candidates: Iterable[str]
) -> tuple[Any, str | None]:
    for field in candidates:
        if field in record:
            return record[field], field
    return None, None


def _iter_jsonl(file_obj: io.TextIOBase) -> Iterator[dict[str, Any]]:
    for line in file_obj:
        raw = line.strip()
        if not raw:
            continue
        value = json.loads(raw)
        if isinstance(value, dict):
            yield value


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


def _iter_json_array(
    file_obj: io.TextIOBase, chunk_size: int = 1 << 20
) -> Iterator[dict[str, Any]]:
    decoder = json.JSONDecoder()
    buffer = ""
    pos = 0
    end_of_stream = False

    while True:
        if pos > 0:
            buffer = buffer[pos:]
            pos = 0

        if not end_of_stream and len(buffer) < chunk_size:
            chunk = file_obj.read(chunk_size)
            if chunk == "":
                end_of_stream = True
            else:
                buffer += chunk

        while pos < len(buffer) and buffer[pos].isspace():
            pos += 1

        if pos >= len(buffer):
            if end_of_stream:
                return
            continue

        char = buffer[pos]
        if char == "[":
            pos += 1
            continue
        if char == ",":
            pos += 1
            continue
        if char == "]":
            return

        try:
            value, end = decoder.raw_decode(buffer, pos)
        except json.JSONDecodeError as err:
            if end_of_stream:
                raise ValueError(
                    "Invalid JSON array payload; failed to decode full array"
                ) from err

            chunk = file_obj.read(chunk_size)
            if chunk == "":
                end_of_stream = True
            else:
                buffer = buffer[pos:] + chunk
                pos = 0
            continue

        pos = end
        if isinstance(value, dict):
            yield value


def _iter_json(file_obj: io.TextIOBase) -> Iterator[dict[str, Any]]:
    prefix = file_obj.read(64 * 1024)
    if prefix == "":
        return

    first_non_ws = next((ch for ch in prefix if not ch.isspace()), None)
    reader = _PrefixedTextReader(prefix, file_obj)

    if first_non_ws == "[":
        yield from _iter_json_array(reader)
        return

    payload = json.load(reader)
    if isinstance(payload, list):
        for item in payload:
            if isinstance(item, dict):
                yield item
        return
    if isinstance(payload, dict):
        if "bets" in payload and isinstance(payload["bets"], list):
            for item in payload["bets"]:
                if isinstance(item, dict):
                    yield item
            return
        yield payload


def _iter_zip(path: Path) -> Iterator[dict[str, Any]]:
    with zipfile.ZipFile(path) as archive:
        for member in archive.namelist():
            lower = member.lower()
            with archive.open(member) as binary:
                if lower.endswith(".jsonl"):
                    text = io.TextIOWrapper(binary, encoding="utf-8")
                    yield from _iter_jsonl(text)
                elif lower.endswith(".json"):
                    text = io.TextIOWrapper(binary, encoding="utf-8")
                    yield from _iter_json(text)
                elif lower.endswith(".csv"):
                    text = io.TextIOWrapper(binary, encoding="utf-8")
                    yield from _iter_csv(text)


def iter_bet_records(path: Path) -> Iterator[dict[str, Any]]:
    lower_name = path.name.lower()
    lower_suffix = path.suffix.lower()

    if lower_name.endswith(".jsonl.gz"):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            yield from _iter_jsonl(f)
        return
    if lower_name.endswith(".json.gz"):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            yield from _iter_json(f)
        return
    if lower_suffix == ".jsonl":
        with path.open("r", encoding="utf-8") as f:
            yield from _iter_jsonl(f)
        return
    if lower_suffix == ".json":
        with path.open("r", encoding="utf-8") as f:
            yield from _iter_json(f)
        return
    if lower_suffix == ".csv":
        with path.open("r", encoding="utf-8", newline="") as f:
            yield from _iter_csv(f)
        return
    if lower_suffix == ".parquet":
        yield from _iter_parquet(path)
        return
    if lower_suffix == ".zip":
        yield from _iter_zip(path)
        return
    raise ValueError(f"Unsupported file format: {path}")


def discover_bet_files(raw_path: Path) -> list[Path]:
    if raw_path.is_file():
        return [raw_path]
    if not raw_path.exists():
        raise FileNotFoundError(f"Raw path does not exist: {raw_path}")
    if not raw_path.is_dir():
        raise ValueError(f"Raw path must be a file or directory: {raw_path}")

    patterns = (
        "bets.*",
        "*bets*.jsonl",
        "*bets*.jsonl.gz",
        "*bets*.csv",
        "*bets*.json",
        "*bets*.parquet",
        "*bets*.zip",
    )
    found: list[Path] = []
    for pattern in patterns:
        found.extend(sorted(raw_path.glob(pattern)))

    deduped = sorted(dict.fromkeys(found))
    if not deduped:
        raise FileNotFoundError(f"No bets files found under {raw_path}")
    return deduped


def load_question_ids(questions_path: Path) -> list[str]:
    frame = pd.read_parquet(questions_path)
    id_column = None
    for candidate in ("question_id", "id"):
        if candidate in frame.columns:
            id_column = candidate
            break

    if id_column is None:
        raise ValueError(
            "questions.parquet must contain `question_id` or `id` to join bets by market id"
        )

    ids: list[str] = []
    seen: set[str] = set()
    for raw in frame[id_column].tolist():
        value = _coerce_str(raw)
        if value is None or value in seen:
            continue
        seen.add(value)
        ids.append(value)
    return ids


def _empty_bettor_counts(question_ids: Iterable[str]) -> pd.DataFrame:
    ordered = sorted(question_ids)
    return pd.DataFrame(
        {
            "question_id": pd.Series(ordered, dtype="string"),
            "n_unique_bettors": pd.Series([0] * len(ordered), dtype="int64"),
        }
    )


def _empty_timelines() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "question_id": pd.Series(dtype="string"),
            "t_ms": pd.Series(dtype="Int64"),
            "p_market": pd.Series(dtype="float64"),
        }
    )


def ingest_manifold_bets(
    records: Iterable[dict[str, Any]],
    question_ids: Iterable[str],
    *,
    logger: logging.Logger | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame | None, dict[str, int], bool]:
    log = logger or logging.getLogger(__name__)
    question_id_set = set(question_ids)

    counts: Counter[str] = Counter()
    users_by_question: dict[str, set[str]] = {}
    timeline_rows: list[dict[str, Any]] = []
    prob_field_seen = False

    for record in records:
        counts["rows_total"] += 1
        if not isinstance(record, dict):
            counts["rows_dropped_invalid_record"] += 1
            continue

        prob_value, prob_field = _extract_first_with_key(record, PROB_AFTER_FIELDS)
        if prob_field is not None:
            prob_field_seen = True
            counts[f"prob_field_seen_{prob_field}"] += 1

        market_value, _ = _extract_first_with_key(record, MARKET_ID_FIELDS)
        market_id = _coerce_str(market_value)
        if market_id is None:
            counts["rows_dropped_missing_market_id"] += 1
            continue
        if market_id not in question_id_set:
            counts["rows_dropped_not_in_questions"] += 1
            continue

        counts["rows_kept_after_join"] += 1
        user_id = _coerce_str(record.get("userId"))
        if user_id is not None:
            users_by_question.setdefault(market_id, set()).add(user_id)
        else:
            counts["rows_missing_user_id"] += 1

        t_ms = _coerce_epoch_ms(record.get("createdTime"))
        if t_ms is None:
            counts["timeline_rows_dropped_missing_time"] += 1
            continue

        if prob_field is None:
            counts["timeline_rows_dropped_missing_prob_field"] += 1
            continue

        prob = _coerce_float(prob_value)
        if prob is None:
            counts["timeline_rows_dropped_missing_prob_value"] += 1
            continue

        if prob < 0.0:
            counts["timeline_probs_clamped_low"] += 1
            prob = 0.0
        elif prob > 1.0:
            counts["timeline_probs_clamped_high"] += 1
            prob = 1.0

        timeline_rows.append({"question_id": market_id, "t_ms": t_ms, "p_market": prob})
        counts["timeline_rows_kept"] += 1

    bettor_counts = _empty_bettor_counts(question_id_set)
    if users_by_question:
        bettor_counts["n_unique_bettors"] = bettor_counts["question_id"].map(
            lambda q: len(users_by_question.get(str(q), set()))
        )
        bettor_counts["n_unique_bettors"] = bettor_counts["n_unique_bettors"].astype("int64")

    timeline_frame: pd.DataFrame | None
    if not prob_field_seen:
        timeline_frame = None
    elif timeline_rows:
        timeline_frame = pd.DataFrame(timeline_rows, columns=TIMELINE_COLUMNS)
        timeline_frame["t_ms"] = timeline_frame["t_ms"].astype("Int64")
        timeline_frame["p_market"] = timeline_frame["p_market"].astype("float64")
        timeline_frame = timeline_frame.sort_values(
            ["question_id", "t_ms"], kind="mergesort"
        ).reset_index(drop=True)
    else:
        timeline_frame = _empty_timelines()

    low = counts.get("timeline_probs_clamped_low", 0)
    high = counts.get("timeline_probs_clamped_high", 0)
    if low or high:
        log.warning(
            "Clamped out-of-range probabilities to [0,1]: below_zero=%d above_one=%d",
            low,
            high,
        )

    return bettor_counts, timeline_frame, dict(counts), prob_field_seen


def _iso_now() -> str:
    return datetime.now(UTC).isoformat()


def _write_blocker_note(path: Path, *, raw: Path, input_files: list[Path]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# BLOCKER: Probability-After Field Missing in Bets Dump",
        "",
        f"Timestamp: {_iso_now()}",
        f"Raw input argument: `{raw}`",
        "",
        "The ingestion scanned the bets dump but could not find any probability-after field.",
        "Expected one of:",
        "- `probAfter`",
        "- `probabilityAfter`",
        "",
        "Because no probability-after field exists, `prob_timelines.parquet` was not produced.",
        "`bettor_counts.parquet` was produced as requested.",
        "",
        "Scanned files:",
    ]
    lines.extend(f"- `{file_path}`" for file_path in input_files)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_manifold_bets_ingestion(
    raw: Path,
    questions_path: Path,
    out_dir: Path,
    *,
    max_records: int | None = 10_000,
    blocker_path: Path = Path("docs/probability_source_blocker.md"),
    logger: logging.Logger | None = None,
) -> BetsIngestionResult:
    if max_records is not None and max_records <= 0:
        raise ValueError("max_records must be positive when provided")

    input_files = discover_bet_files(raw)
    question_ids = load_question_ids(questions_path)
    records = chain.from_iterable(iter_bet_records(path) for path in input_files)
    if max_records is not None:
        records = islice(records, max_records)

    bettor_counts, timelines, counts, prob_field_seen = ingest_manifold_bets(
        records=records,
        question_ids=question_ids,
        logger=logger,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    bettor_counts_path = out_dir / "bettor_counts.parquet"
    prob_timelines_path = out_dir / "prob_timelines.parquet"
    manifest_path = out_dir / "manifest.bets.json"

    bettor_counts.to_parquet(bettor_counts_path, index=False)

    written_timeline_path: Path | None
    written_blocker_path: Path | None
    if prob_field_seen and timelines is not None:
        timelines.to_parquet(prob_timelines_path, index=False)
        written_timeline_path = prob_timelines_path
        written_blocker_path = None
    else:
        written_timeline_path = None
        written_blocker_path = blocker_path
        _write_blocker_note(written_blocker_path, raw=raw, input_files=input_files)

    payload = {
        "command": "ingest_manifold_bets",
        "timestamp": _iso_now(),
        "inputs": {
            "raw": str(raw),
            "files": [str(path) for path in input_files],
            "questions": str(questions_path),
            "question_ids": len(question_ids),
            "max_records": max_records,
        },
        "counts": {
            **counts,
            "input_files": len(input_files),
            "output_bettor_rows": int(bettor_counts.shape[0]),
            "output_timeline_rows": int(0 if timelines is None else timelines.shape[0]),
        },
        "outputs": {
            "bettor_counts": str(bettor_counts_path),
            "prob_timelines": str(written_timeline_path) if written_timeline_path else None,
            "blocker": str(written_blocker_path) if written_blocker_path else None,
        },
        "hashes": {
            "inputs": {str(path): sha256_file(path) for path in input_files},
            "outputs": {
                str(bettor_counts_path): sha256_file(bettor_counts_path),
                **(
                    {str(written_timeline_path): sha256_file(written_timeline_path)}
                    if written_timeline_path
                    else {}
                ),
            },
        },
    }
    manifest_path.write_bytes(canonical_json_dumps(payload))

    return BetsIngestionResult(
        bettor_counts_path=bettor_counts_path,
        prob_timelines_path=written_timeline_path,
        manifest_path=manifest_path,
        blocker_path=written_blocker_path,
        counts=payload["counts"],
    )
