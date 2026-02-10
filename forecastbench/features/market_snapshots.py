"""Build fixed-offset market probability snapshots."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from forecastbench.utils.hashing import canonical_json_dumps, sha256_file

DEFAULT_SNAPSHOT_OFFSETS = ("30d", "7d", "1d", "6h", "1h")

_OFFSET_UNITS_MS = {
    "d": 24 * 60 * 60 * 1000,
    "h": 60 * 60 * 1000,
}


@dataclass(frozen=True)
class SnapshotBuildResult:
    snapshots_path: Path
    manifest_path: Path
    counts: dict[str, int]
    coverage: dict[str, dict[str, float | int]]


def _iso_now() -> str:
    return datetime.now(UTC).isoformat()


def parse_snapshot_offsets(
    offsets: str | list[str] | tuple[str, ...] | None,
) -> list[tuple[str, int]]:
    if offsets is None:
        tokens = list(DEFAULT_SNAPSHOT_OFFSETS)
    elif isinstance(offsets, str):
        tokens = [token.strip() for token in offsets.split(",") if token.strip()]
    else:
        tokens = []
        for value in offsets:
            tokens.extend(token.strip() for token in str(value).split(",") if token.strip())

    if not tokens:
        raise ValueError("At least one snapshot offset must be provided")

    parsed: list[tuple[str, int]] = []
    seen: set[str] = set()
    for token in tokens:
        if token in seen:
            raise ValueError(f"Duplicate snapshot offset: {token}")
        seen.add(token)

        unit = token[-1]
        magnitude_text = token[:-1]
        if unit not in _OFFSET_UNITS_MS or not magnitude_text.isdigit():
            raise ValueError(
                "Invalid offset "
                f"`{token}`. Supported forms are integer days/hours, e.g. 30d,7d,1d,6h,1h"
            )

        magnitude = int(magnitude_text)
        if magnitude <= 0:
            raise ValueError(f"Offset must be positive: {token}")

        parsed.append((token, magnitude * _OFFSET_UNITS_MS[unit]))

    return parsed


def _first_present_column(frame: pd.DataFrame, candidates: tuple[str, ...], *, label: str) -> str:
    for candidate in candidates:
        if candidate in frame.columns:
            return candidate
    joined = ", ".join(candidates)
    raise ValueError(f"Missing required {label} column; expected one of: {joined}")


def _to_epoch_ms(series: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(series):
        return (series.astype("int64") // 1_000_000).astype("float64")

    numeric = pd.to_numeric(series, errors="coerce")
    if numeric.notna().all() or pd.api.types.is_numeric_dtype(series):
        return numeric.astype("float64")

    parsed_dt = pd.to_datetime(series, errors="coerce", utc=True)
    parsed_ms = pd.Series(float("nan"), index=series.index, dtype="float64")
    valid_dt_mask = parsed_dt.notna()
    parsed_ms.loc[valid_dt_mask] = (
        parsed_dt.loc[valid_dt_mask].astype("int64") // 1_000_000
    ).astype("float64")

    return numeric.where(numeric.notna(), parsed_ms)


def _normalize_questions(questions: pd.DataFrame) -> pd.DataFrame:
    id_col = _first_present_column(questions, ("question_id", "id"), label="question id")
    close_col = _first_present_column(
        questions,
        ("closeTime", "close_time_ms", "close_time", "close"),
        label="close time",
    )

    frame = questions[[id_col, close_col]].rename(
        columns={id_col: "question_id", close_col: "close_time_ms"}
    )
    frame["question_id"] = frame["question_id"].astype("string").str.strip()
    close_ms = _to_epoch_ms(frame["close_time_ms"])
    frame["close_time_ms"] = close_ms.astype("Int64")

    frame = frame[frame["question_id"].notna() & (frame["question_id"] != "")]
    frame = frame.drop_duplicates(subset=["question_id"], keep="first")
    return frame.reset_index(drop=True)


def _normalize_bettor_counts(bettor_counts: pd.DataFrame) -> pd.DataFrame:
    id_col = _first_present_column(bettor_counts, ("question_id", "id"), label="question id")
    bettors_col = _first_present_column(
        bettor_counts,
        ("n_unique_bettors", "unique_bettors", "bettor_count"),
        label="unique bettor count",
    )

    frame = bettor_counts[[id_col, bettors_col]].rename(
        columns={id_col: "question_id", bettors_col: "n_unique_bettors"}
    )
    frame["question_id"] = frame["question_id"].astype("string").str.strip()
    frame["n_unique_bettors"] = pd.to_numeric(
        frame["n_unique_bettors"], errors="coerce"
    ).fillna(0)

    frame = frame[frame["question_id"].notna() & (frame["question_id"] != "")]
    frame = (
        frame.groupby("question_id", as_index=False)["n_unique_bettors"]
        .max()
        .reset_index(drop=True)
    )
    frame["n_unique_bettors"] = frame["n_unique_bettors"].astype("int64")
    return frame


def _normalize_timelines(timelines: pd.DataFrame) -> pd.DataFrame:
    id_col = _first_present_column(timelines, ("question_id", "id"), label="question id")
    t_col = _first_present_column(timelines, ("t_ms", "timestamp", "time_ms"), label="time")
    p_col = _first_present_column(
        timelines,
        ("p_market", "price", "prob"),
        label="market probability",
    )

    frame = timelines[[id_col, t_col, p_col]].rename(
        columns={id_col: "question_id", t_col: "t_ms", p_col: "p_market"}
    )
    frame["question_id"] = frame["question_id"].astype("string").str.strip()
    frame["t_ms"] = _to_epoch_ms(frame["t_ms"]).astype("Int64")
    frame["p_market"] = pd.to_numeric(frame["p_market"], errors="coerce")

    frame = frame[
        frame["question_id"].notna()
        & (frame["question_id"] != "")
        & frame["t_ms"].notna()
        & frame["p_market"].notna()
    ]
    frame = frame.sort_values(["question_id", "t_ms"], kind="mergesort").reset_index(drop=True)
    return frame


def _build_snapshot_frame(
    *,
    eligible_questions: pd.DataFrame,
    timelines: pd.DataFrame,
    offsets: list[tuple[str, int]],
) -> pd.DataFrame:
    offset_frame = pd.DataFrame(offsets, columns=["offset_name", "offset_ms"])
    targets = eligible_questions.assign(_k=1).merge(offset_frame.assign(_k=1), on="_k").drop(
        columns=["_k"]
    )
    targets["target_time_ms"] = targets["close_time_ms"] - targets["offset_ms"]
    targets = targets.sort_values(["target_time_ms", "question_id"], kind="mergesort").reset_index(
        drop=True
    )

    if timelines.empty:
        merged = targets.copy()
        merged["t_ms"] = pd.Series(pd.NA, index=merged.index, dtype="Int64")
        merged["p_market"] = pd.Series(float("nan"), index=merged.index, dtype="float64")
    else:
        merged = pd.merge_asof(
            left=targets,
            right=timelines.sort_values(["t_ms", "question_id"], kind="mergesort"),
            left_on="target_time_ms",
            right_on="t_ms",
            by="question_id",
            direction="backward",
            allow_exact_matches=True,
        )

    result = merged[["question_id", "offset_name", "t_ms", "p_market"]].rename(
        columns={"t_ms": "snapshot_time_ms"}
    )

    offset_order = [name for name, _ in offsets]
    result["offset_name"] = pd.Categorical(
        result["offset_name"], categories=offset_order, ordered=True
    )
    result = result.sort_values(["question_id", "offset_name"], kind="mergesort").reset_index(
        drop=True
    )

    result["question_id"] = result["question_id"].astype("string")
    result["offset_name"] = result["offset_name"].astype("string")
    result["snapshot_time_ms"] = result["snapshot_time_ms"].astype("Int64")
    result["p_market"] = pd.to_numeric(result["p_market"], errors="coerce")
    return result


def _coverage_by_offset(
    snapshot_frame: pd.DataFrame, offsets: list[tuple[str, int]]
) -> dict[str, dict[str, float | int]]:
    coverage: dict[str, dict[str, float | int]] = {}
    for offset_name, _ in offsets:
        offset_rows = snapshot_frame[snapshot_frame["offset_name"] == offset_name]
        total = int(offset_rows.shape[0])
        available = int(offset_rows["snapshot_time_ms"].notna().sum())
        fraction = float(available / total) if total else 0.0
        coverage[offset_name] = {
            "available_markets": available,
            "total_markets": total,
            "fraction_available": fraction,
        }
    return coverage


def run_market_snapshot_build(
    *,
    questions_path: Path,
    timelines_path: Path,
    bettors_path: Path,
    out_path: Path,
    min_unique_bettors: int = 4,
    offsets: str | list[str] | tuple[str, ...] | None = None,
    manifest_path: Path | None = None,
) -> SnapshotBuildResult:
    if min_unique_bettors < 0:
        raise ValueError("min_unique_bettors must be >= 0")

    parsed_offsets = parse_snapshot_offsets(offsets)

    questions_raw = pd.read_parquet(questions_path)
    timelines_raw = pd.read_parquet(timelines_path)
    bettors_raw = pd.read_parquet(bettors_path)

    questions = _normalize_questions(questions_raw)
    bettors = _normalize_bettor_counts(bettors_raw)
    timelines = _normalize_timelines(timelines_raw)

    questions_with_bettors = questions.merge(
        bettors,
        on="question_id",
        how="left",
    )
    questions_with_bettors["n_unique_bettors"] = (
        questions_with_bettors["n_unique_bettors"].fillna(0).astype("int64")
    )

    low_bettor_mask = questions_with_bettors["n_unique_bettors"] < min_unique_bettors
    missing_close_mask = questions_with_bettors["close_time_ms"].isna()

    eligible = questions_with_bettors[~low_bettor_mask & ~missing_close_mask][
        ["question_id", "close_time_ms"]
    ].reset_index(drop=True)

    if eligible.empty:
        snapshots = pd.DataFrame(
            {
                "question_id": pd.Series(dtype="string"),
                "offset_name": pd.Series(dtype="string"),
                "snapshot_time_ms": pd.Series(dtype="Int64"),
                "p_market": pd.Series(dtype="float64"),
            }
        )
    else:
        eligible_ids = set(eligible["question_id"].tolist())
        eligible_timelines = timelines[timelines["question_id"].isin(eligible_ids)].reset_index(
            drop=True
        )
        snapshots = _build_snapshot_frame(
            eligible_questions=eligible,
            timelines=eligible_timelines,
            offsets=parsed_offsets,
        )

    coverage = _coverage_by_offset(snapshots, parsed_offsets)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    snapshots.to_parquet(out_path, index=False)

    resolved_manifest_path = (
        manifest_path if manifest_path is not None else out_path.parent / "manifest.snapshots.json"
    )
    resolved_manifest_path.parent.mkdir(parents=True, exist_ok=True)

    counts = {
        "input_question_rows": int(questions_raw.shape[0]),
        "input_timeline_rows": int(timelines_raw.shape[0]),
        "input_bettor_rows": int(bettors_raw.shape[0]),
        "questions_after_normalization": int(questions.shape[0]),
        "questions_missing_close_time": int(missing_close_mask.sum()),
        "questions_dropped_low_unique_bettors": int(low_bettor_mask.sum()),
        "questions_eligible": int(eligible.shape[0]),
        "output_rows": int(snapshots.shape[0]),
        "output_rows_with_snapshot": int(snapshots["snapshot_time_ms"].notna().sum()),
        "offset_count": int(len(parsed_offsets)),
    }

    manifest_payload: dict[str, Any] = {
        "command": "build_market_snapshots",
        "timestamp": _iso_now(),
        "inputs": {
            "questions": str(questions_path),
            "timelines": str(timelines_path),
            "bettors": str(bettors_path),
            "min_unique_bettors": int(min_unique_bettors),
            "offsets": [name for name, _ in parsed_offsets],
        },
        "counts": counts,
        "coverage": coverage,
        "outputs": {
            "market_snapshots": str(out_path),
        },
        "hashes": {
            "inputs": {
                str(questions_path): sha256_file(questions_path),
                str(timelines_path): sha256_file(timelines_path),
                str(bettors_path): sha256_file(bettors_path),
            },
            "outputs": {
                str(out_path): sha256_file(out_path),
            },
        },
    }
    resolved_manifest_path.write_bytes(canonical_json_dumps(manifest_payload))

    return SnapshotBuildResult(
        snapshots_path=out_path,
        manifest_path=resolved_manifest_path,
        counts=counts,
        coverage=coverage,
    )
