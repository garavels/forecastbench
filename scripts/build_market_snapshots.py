#!/usr/bin/env python3
"""Build fixed-offset probability snapshots per market."""

from __future__ import annotations

import argparse
from pathlib import Path

from forecastbench.features.market_snapshots import run_market_snapshot_build


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build fixed-offset market snapshots from timeline probabilities"
    )
    parser.add_argument(
        "--questions",
        required=True,
        type=Path,
        help="Path to questions.parquet",
    )
    parser.add_argument(
        "--timelines",
        required=True,
        type=Path,
        help="Path to prob_timelines.parquet",
    )
    parser.add_argument(
        "--bettors",
        required=True,
        type=Path,
        help="Path to bettor_counts.parquet",
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Output path for market_snapshots.parquet",
    )
    parser.add_argument(
        "--manifest",
        default=None,
        type=Path,
        help="Optional path for manifest.snapshots.json (default: alongside --out)",
    )
    parser.add_argument(
        "--min_unique_bettors",
        type=int,
        default=4,
        help="Minimum unique bettors required per market (default: 4)",
    )
    parser.add_argument(
        "--offsets",
        default="30d,7d,1d,6h,1h",
        help="Comma-separated offsets before closeTime (default: 30d,7d,1d,6h,1h)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = run_market_snapshot_build(
        questions_path=args.questions,
        timelines_path=args.timelines,
        bettors_path=args.bettors,
        out_path=args.out,
        manifest_path=args.manifest,
        min_unique_bettors=args.min_unique_bettors,
        offsets=args.offsets,
    )

    print(
        "snapshot build complete "
        f"rows={result.counts.get('output_rows', 0)} "
        f"rows_with_snapshot={result.counts.get('output_rows_with_snapshot', 0)} "
        f"snapshots={result.snapshots_path} "
        f"manifest={result.manifest_path}"
    )


if __name__ == "__main__":
    main()
