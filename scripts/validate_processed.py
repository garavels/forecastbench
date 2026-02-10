#!/usr/bin/env python3
"""Validate processed benchmark artifacts."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from forecastbench.features.market_snapshots import DEFAULT_SNAPSHOT_OFFSETS

EXTREME_LOW_COVERAGE = 0.2

REQUIRED_QUESTION_COLUMNS = (
    "id",
    "title",
    "createdTime",
    "closeTime",
    "resolutionTime",
    "outcome",
)

REQUIRED_SNAPSHOT_COLUMNS = (
    "question_id",
    "offset_name",
    "snapshot_time_ms",
    "p_market",
)


@dataclass
class ValidationResult:
    errors: list[str]
    warnings: list[str]
    question_count: int
    coverage: float | None

    @property
    def passed(self) -> bool:
        return not self.errors


def _to_numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def _require_columns(frame: pd.DataFrame, required: Sequence[str], *, name: str) -> list[str]:
    missing = [column for column in required if column not in frame.columns]
    if not missing:
        return []
    return [f"{name} missing required columns: {', '.join(missing)}"]


def validate_processed(
    *,
    processed_dir: Path,
    min_coverage: float = 0.5,
    allowed_offsets: Sequence[str] = DEFAULT_SNAPSHOT_OFFSETS,
) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    if not 0.0 <= min_coverage <= 1.0:
        raise ValueError("--min_coverage must be within [0,1]")

    questions_path = processed_dir / "questions.parquet"
    snapshots_path = processed_dir / "market_snapshots.parquet"

    if not questions_path.exists():
        return ValidationResult(
            errors=[f"missing input file: {questions_path}"],
            warnings=[],
            question_count=0,
            coverage=None,
        )

    questions = pd.read_parquet(questions_path)
    errors.extend(
        _require_columns(questions, REQUIRED_QUESTION_COLUMNS, name="questions")
    )
    if errors:
        return ValidationResult(
            errors=errors,
            warnings=warnings,
            question_count=0,
            coverage=None,
        )

    question_ids = questions["id"].astype("string").str.strip()
    created_ms = _to_numeric(questions["createdTime"])
    close_ms = _to_numeric(questions["closeTime"])
    resolution_ms = _to_numeric(questions["resolutionTime"])
    outcomes = _to_numeric(questions["outcome"])
    titles = questions["title"].astype("string").str.strip()

    question_count = len(questions)
    duplicate_mask = question_ids.duplicated(keep=False)
    if duplicate_mask.any():
        duplicate_count = int(duplicate_mask.sum())
        errors.append(f"questions contains duplicate ids: {duplicate_count} duplicated rows")

    invalid_outcome_mask = ~(outcomes.isin([0, 1]))
    if invalid_outcome_mask.any():
        errors.append(
            "questions has invalid outcome values in "
            f"{int(invalid_outcome_mask.sum())} rows"
        )

    close_null_mask = close_ms.isna()
    if close_null_mask.any():
        errors.append(f"questions has null/invalid closeTime in {int(close_null_mask.sum())} rows")

    resolution_null_mask = resolution_ms.isna()
    if resolution_null_mask.any():
        errors.append(
            f"questions has null/invalid resolutionTime in {int(resolution_null_mask.sum())} rows"
        )

    ordering_mask = ~(created_ms <= close_ms) | ~(close_ms <= resolution_ms)
    ordering_mask = ordering_mask.fillna(True)
    if ordering_mask.any():
        errors.append(
            f"questions violates createdTime <= closeTime <= resolutionTime in "
            f"{int(ordering_mask.sum())} rows"
        )

    empty_title_mask = titles.isna() | (titles == "")
    if empty_title_mask.any():
        errors.append(f"questions has empty title in {int(empty_title_mask.sum())} rows")

    coverage: float | None = None

    if snapshots_path.exists():
        snapshots = pd.read_parquet(snapshots_path)
        errors.extend(
            _require_columns(
                snapshots,
                REQUIRED_SNAPSHOT_COLUMNS,
                name="market_snapshots",
            )
        )
        if not errors:
            snapshot_question_ids = snapshots["question_id"].astype("string").str.strip()
            snapshot_time_ms = _to_numeric(snapshots["snapshot_time_ms"])
            p_market = _to_numeric(snapshots["p_market"])
            offsets = snapshots["offset_name"].astype("string").str.strip()

            known_question_ids = set(question_ids.dropna())
            unknown_qid_mask = snapshot_question_ids.isna() | (
                ~snapshot_question_ids.isin(known_question_ids)
            )
            if unknown_qid_mask.any():
                errors.append(
                    "market_snapshots contains unknown question_id values in "
                    f"{int(unknown_qid_mask.sum())} rows"
                )

            invalid_prob_mask = p_market.notna() & ((p_market < 0.0) | (p_market > 1.0))
            if invalid_prob_mask.any():
                errors.append(
                    "market_snapshots has p_market outside [0,1] in "
                    f"{int(invalid_prob_mask.sum())} rows"
                )

            invalid_offset_mask = offsets.isna() | (~offsets.isin(set(allowed_offsets)))
            if invalid_offset_mask.any():
                errors.append(
                    "market_snapshots contains unsupported offset_name values in "
                    f"{int(invalid_offset_mask.sum())} rows"
                )

            close_by_question = pd.Series(close_ms.values, index=question_ids)
            close_for_snapshot = snapshot_question_ids.map(close_by_question)
            invalid_snapshot_time_mask = (
                snapshot_time_ms.notna()
                & close_for_snapshot.notna()
                & (snapshot_time_ms > close_for_snapshot)
            )
            if invalid_snapshot_time_mask.any():
                errors.append(
                    "market_snapshots has snapshot_time_ms after question closeTime in "
                    f"{int(invalid_snapshot_time_mask.sum())} rows"
                )

            valid_snapshot_mask = p_market.notna() & snapshot_time_ms.notna()
            questions_with_snapshot = set(snapshot_question_ids[valid_snapshot_mask].dropna())
            denominator = len(known_question_ids)
            coverage = (len(questions_with_snapshot) / denominator) if denominator else 0.0

            if coverage < EXTREME_LOW_COVERAGE:
                errors.append(
                    "snapshot coverage is extremely low: "
                    f"{coverage:.3f} < {EXTREME_LOW_COVERAGE:.1f}"
                )
            elif coverage < min_coverage:
                warnings.append(
                    f"snapshot coverage below min_coverage: {coverage:.3f} < {min_coverage:.3f}"
                )
    else:
        warnings.append(
            "optional snapshots file not found, skipping snapshot checks: "
            f"{snapshots_path}"
        )

    return ValidationResult(
        errors=errors,
        warnings=warnings,
        question_count=question_count,
        coverage=coverage,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate processed benchmark parquet artifacts")
    parser.add_argument(
        "--processed",
        required=True,
        type=Path,
        help=(
            "Processed data directory containing questions.parquet and optional "
            "market_snapshots.parquet"
        ),
    )
    parser.add_argument(
        "--min_coverage",
        type=float,
        default=0.5,
        help="Warn when snapshot market coverage is below this value (default: 0.5)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = validate_processed(processed_dir=args.processed, min_coverage=args.min_coverage)

    for warning in result.warnings:
        print(f"WARNING: {warning}")

    if result.errors:
        for error in result.errors:
            print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)

    coverage_text = "n/a" if result.coverage is None else f"{result.coverage:.3f}"
    print(
        "validation passed "
        f"questions={result.question_count} "
        f"coverage={coverage_text}"
    )


if __name__ == "__main__":
    main()
