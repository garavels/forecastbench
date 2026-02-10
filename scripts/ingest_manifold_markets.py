#!/usr/bin/env python3
"""Ingest Manifold markets into question artifacts."""

from __future__ import annotations

import argparse
from pathlib import Path

from forecastbench.ingest.manifold_markets import run_manifold_markets_ingestion


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ingest Manifold market data into questions.parquet/questions.jsonl"
    )
    parser.add_argument(
        "--raw",
        required=True,
        type=Path,
        help="Path to raw markets file, or directory containing markets.* files.",
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Output directory (writes questions.parquet, questions.jsonl, manifest.markets.json).",
    )
    parser.add_argument(
        "--liquidity_min",
        type=float,
        default=100.0,
        help="Minimum liquidity threshold when liquidity field exists (default: 100).",
    )
    parser.add_argument(
        "--max_rows",
        type=int,
        default=None,
        help="Optional cap on output rows after deterministic sorting.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = run_manifold_markets_ingestion(
        raw=args.raw,
        out_dir=args.out,
        liquidity_min=args.liquidity_min,
        max_output_rows=args.max_rows,
    )
    print(
        "ingest complete "
        f"rows={result.counts.get('output_rows', 0)} "
        f"questions={result.questions_path} "
        f"jsonl={result.questions_jsonl_path} "
        f"manifest={result.manifest_path}"
    )


if __name__ == "__main__":
    main()
