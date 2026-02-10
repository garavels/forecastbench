#!/usr/bin/env python3
"""Compute descriptive statistics for processed benchmark artifacts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd


def _to_numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def _float_or_none(value: Any) -> float | None:
    if pd.isna(value):
        return None
    return float(value)


def _distribution(series: pd.Series) -> dict[str, Any]:
    numeric = _to_numeric(series).dropna()
    if numeric.empty:
        return {
            "count_non_null": 0,
            "mean": None,
            "std": None,
            "min": None,
            "max": None,
            "quantiles": {},
        }

    quantiles = numeric.quantile([0.1, 0.25, 0.5, 0.75, 0.9]).to_dict()
    return {
        "count_non_null": int(numeric.shape[0]),
        "mean": _float_or_none(numeric.mean()),
        "std": _float_or_none(numeric.std(ddof=0)),
        "min": _float_or_none(numeric.min()),
        "max": _float_or_none(numeric.max()),
        "quantiles": {
            "p10": _float_or_none(quantiles.get(0.1)),
            "p25": _float_or_none(quantiles.get(0.25)),
            "p50": _float_or_none(quantiles.get(0.5)),
            "p75": _float_or_none(quantiles.get(0.75)),
            "p90": _float_or_none(quantiles.get(0.9)),
        },
    }


def _resolution_counts_by_year(resolution_time: pd.Series) -> dict[str, int]:
    resolution_ms = _to_numeric(resolution_time)
    years = pd.to_datetime(resolution_ms, unit="ms", utc=True, errors="coerce").dt.year
    year_counts = years.dropna().astype(int).value_counts().sort_index()
    return {str(year): int(count) for year, count in year_counts.items()}


def _snapshot_stats(questions: pd.DataFrame, snapshots_path: Path) -> dict[str, Any] | None:
    if not snapshots_path.exists():
        return None

    snapshots = pd.read_parquet(snapshots_path)
    required = {"question_id", "offset_name", "snapshot_time_ms", "p_market"}
    if not required.issubset(set(snapshots.columns)):
        return None

    question_ids = questions["id"].astype("string").str.strip()
    known_ids = set(question_ids.dropna())
    denominator = len(known_ids)

    snapshot_qids = snapshots["question_id"].astype("string").str.strip()
    snapshot_time_ms = _to_numeric(snapshots["snapshot_time_ms"])
    p_market = _to_numeric(snapshots["p_market"])
    valid_snapshot_mask = (
        snapshot_time_ms.notna() & p_market.notna() & snapshot_qids.isin(known_ids)
    )

    coverage_per_offset: dict[str, dict[str, float | int]] = {}
    offsets = sorted(
        value
        for value in (
            snapshots["offset_name"]
            .dropna()
            .astype("string")
            .str.strip()
            .unique()
            .tolist()
        )
    )
    for offset in offsets:
        rows = snapshots["offset_name"].astype("string").str.strip() == offset
        available_markets = int(snapshot_qids[rows & valid_snapshot_mask].nunique())
        fraction = (available_markets / denominator) if denominator else 0.0
        coverage_per_offset[offset] = {
            "available_markets": available_markets,
            "total_markets": denominator,
            "fraction_available": round(float(fraction), 6),
        }

    per_question_counts = snapshot_qids[valid_snapshot_mask].value_counts()
    avg_snapshots = (
        per_question_counts.reindex(pd.Index(sorted(known_ids)), fill_value=0).mean()
        if denominator
        else 0.0
    )

    return {
        "coverage_per_offset": coverage_per_offset,
        "average_snapshots_per_question": round(float(avg_snapshots), 6),
    }


def compute_stats(*, processed_dir: Path) -> dict[str, Any]:
    questions_path = processed_dir / "questions.parquet"
    snapshots_path = processed_dir / "market_snapshots.parquet"
    bettor_counts_path = processed_dir / "bettor_counts.parquet"

    if not questions_path.exists():
        raise FileNotFoundError(f"questions file not found: {questions_path}")

    questions = pd.read_parquet(questions_path)
    required_question_columns = {"id", "resolutionTime", "liquidity"}
    missing = required_question_columns - set(questions.columns)
    if missing:
        joined = ", ".join(sorted(missing))
        raise ValueError(f"questions.parquet missing required columns for stats: {joined}")

    stats: dict[str, Any] = {
        "counts": {
            "questions": int(len(questions)),
            "resolution_year": _resolution_counts_by_year(questions["resolutionTime"]),
        },
        "liquidity_distribution": _distribution(questions["liquidity"]),
        "n_unique_bettors_distribution": None,
        "snapshot_coverage_per_offset": {},
        "average_snapshots_per_question": None,
    }

    if bettor_counts_path.exists():
        bettor_counts = pd.read_parquet(bettor_counts_path)
        if "n_unique_bettors" in bettor_counts.columns:
            stats["n_unique_bettors_distribution"] = _distribution(
                bettor_counts["n_unique_bettors"]
            )

    snapshot_stats = _snapshot_stats(questions=questions, snapshots_path=snapshots_path)
    if snapshot_stats is not None:
        stats["snapshot_coverage_per_offset"] = snapshot_stats["coverage_per_offset"]
        stats["average_snapshots_per_question"] = snapshot_stats["average_snapshots_per_question"]

    return stats


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compute processed dataset stats")
    parser.add_argument(
        "--processed",
        required=True,
        type=Path,
        help="Processed data directory",
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Output path for stats.json",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    stats = compute_stats(processed_dir=args.processed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(stats, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"stats written: {args.out}")


if __name__ == "__main__":
    main()
