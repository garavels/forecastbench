#!/usr/bin/env python3
"""Ingest Manifold bets into bettor counts and probability timelines."""

from __future__ import annotations

import argparse
from pathlib import Path

from forecastbench.ingest.manifold_bets import run_manifold_bets_ingestion


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Ingest Manifold bets into bettor_counts.parquet and prob_timelines.parquet"
        )
    )
    parser.add_argument(
        "--raw",
        required=True,
        type=Path,
        help="Path to raw bets file, or directory containing bets.* files.",
    )
    parser.add_argument(
        "--questions",
        required=True,
        type=Path,
        help="Path to data/processed/questions.parquet used to filter market ids.",
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help=(
            "Output directory (writes bettor_counts.parquet and "
            "prob_timelines.parquet when possible)."
        ),
    )
    parser.add_argument(
        "--max_records",
        type=int,
        default=10_000,
        help=(
            "Maximum number of parsed bet records to process (default: 10000). "
            "This avoids scanning full multi-GB dumps."
        ),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = run_manifold_bets_ingestion(
        raw=args.raw,
        questions_path=args.questions,
        out_dir=args.out,
        max_records=args.max_records,
    )

    timeline_text = str(result.prob_timelines_path) if result.prob_timelines_path else "MISSING"
    blocker_text = str(result.blocker_path) if result.blocker_path else "none"
    print(
        "ingest complete "
        f"rows={result.counts.get('rows_total', 0)} "
        f"bettor_counts={result.bettor_counts_path} "
        f"prob_timelines={timeline_text} "
        f"blocker={blocker_text} "
        f"manifest={result.manifest_path}"
    )


if __name__ == "__main__":
    main()
