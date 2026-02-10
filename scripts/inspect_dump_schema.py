#!/usr/bin/env python3
"""Inspect Manifold dump schemas and generate a field mapping report."""

from __future__ import annotations

import argparse
import io
import json
import random
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable


DEFAULT_MARKETS_CANDIDATES = [
    Path("data/raw/manifold/markets.json.zip"),
    Path("data/raw/manifold/manifold-contracts-20240706.json.zip"),
]
DEFAULT_BETS_CANDIDATES = [
    Path("data/raw/manifold/bets.json.zip"),
    Path("data/raw/manifold/manifold-dump-bets-04072024.json.zip"),
]


@dataclass
class DumpSummary:
    zip_path: Path
    member_name: str
    total_rows: int = 0
    all_keys: set[str] = field(default_factory=set)
    non_null_counts: Counter[str] = field(default_factory=Counter)
    sample_keys: list[tuple[int, list[str]]] = field(default_factory=list)
    resolution_counts: Counter[str] = field(default_factory=Counter)


def resolve_zip_path(candidates: Iterable[Path], label: str) -> Path:
    for path in candidates:
        if path.exists():
            return path
    searched = ", ".join(str(p) for p in candidates)
    raise FileNotFoundError(f"Could not find {label} zip. Searched: {searched}")


def first_json_member(zip_path: Path) -> str:
    with zipfile.ZipFile(zip_path) as zf:
        for name in zf.namelist():
            if name.lower().endswith(".json"):
                return name
        return zf.namelist()[0]


def iter_top_level_array_objects(zip_path: Path, member_name: str, chunk_size: int = 1 << 20):
    with zipfile.ZipFile(zip_path) as zf:
        with zf.open(member_name) as binary:
            text = io.TextIOWrapper(binary, encoding="utf-8")
            decoder = json.JSONDecoder()
            buffer = ""
            pos = 0

            while True:
                ch = text.read(1)
                if not ch:
                    return
                if ch.isspace():
                    continue
                if ch == "[":
                    break
                raise RuntimeError(f"{zip_path}::{member_name} is not a top-level JSON array")

            while True:
                while True:
                    if pos >= len(buffer):
                        chunk = text.read(chunk_size)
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
                        chunk = text.read(chunk_size)
                        if not chunk:
                            raise
                        buffer = buffer[pos:] + chunk
                        pos = 0


def add_reservoir_sample(
    reservoir: list[tuple[int, list[str]]],
    item: tuple[int, list[str]],
    index: int,
    size: int,
    rng: random.Random,
) -> None:
    if len(reservoir) < size:
        reservoir.append(item)
        return
    replacement = rng.randint(0, index)
    if replacement < size:
        reservoir[replacement] = item


def scan_dump(zip_path: Path, sample_size: int, seed: int, track_resolution: bool) -> DumpSummary:
    member_name = first_json_member(zip_path)
    summary = DumpSummary(zip_path=zip_path, member_name=member_name)
    rng = random.Random(seed)

    for row_idx, obj in enumerate(iter_top_level_array_objects(zip_path, member_name)):
        summary.total_rows += 1
        keys = sorted(obj.keys())
        summary.all_keys.update(keys)
        add_reservoir_sample(summary.sample_keys, (row_idx, keys), row_idx, sample_size, rng)

        for key, value in obj.items():
            if value is not None:
                summary.non_null_counts[key] += 1

        if track_resolution:
            resolution = obj.get("resolution")
            if resolution is not None:
                summary.resolution_counts[str(resolution)] += 1

    summary.sample_keys.sort(key=lambda x: x[0])
    return summary


def select_field(summary: DumpSummary, candidates: list[str]) -> str | None:
    for field_name in candidates:
        if field_name in summary.all_keys:
            return field_name
    return None


def markdown_code_list(sample_keys: list[tuple[int, list[str]]]) -> str:
    lines = []
    for idx, keys in sample_keys:
        lines.append(f"- row_index={idx}: {', '.join(keys)}")
    return "\n".join(lines)


def build_report(
    markets: DumpSummary,
    bets: DumpSummary,
    seed: int,
    sample_size: int,
) -> str:
    blockers: list[str] = []

    markets_rows = [
        ("market id", ["id"]),
        ("question/title", ["question", "title"]),
        ("description", ["description"]),
        ("contractType / outcomeType", ["contractType", "outcomeType"]),
        ("createdTime", ["createdTime"]),
        ("closeTime", ["closeTime"]),
        ("resolutionTime", ["resolutionTime"]),
        ("resolution value", ["resolution"]),
        ("liquidity (or proxy)", ["liquidity", "totalLiquidity", "volume", "pool", "dpmPool"]),
    ]
    bets_rows = [
        ("market id reference (contractId / marketId)", ["contractId", "marketId"]),
        ("createdTime", ["createdTime"]),
        ("userId", ["userId"]),
        ("probability-after field", ["probAfter", "probabilityAfter"]),
    ]

    def render_rows(summary: DumpSummary, rows: list[tuple[str, list[str]]], dataset: str):
        rendered = []
        for canonical, candidates in rows:
            actual = select_field(summary, candidates)
            note = ""
            if actual is None:
                fallback = ", ".join(candidates[1:]) if len(candidates) > 1 else "(none)"
                blockers.append(
                    f"BLOCKER: `{dataset}` missing `{canonical}`. Tried {', '.join(candidates)}. "
                    f"Fallback suggestion: {fallback}."
                )
                actual = "**MISSING**"
                note = "BLOCKER"
            elif actual != candidates[0]:
                note = f"`{candidates[0]}` not present; using `{actual}`."
            rendered.append((canonical, actual, note))
        return rendered

    rendered_markets = render_rows(markets, markets_rows, "markets")
    rendered_bets = render_rows(bets, bets_rows, "bets")

    top_resolutions = ", ".join(
        f"{key} ({count})" for key, count in markets.resolution_counts.most_common(10)
    )
    contract_type_present = "contractType" in markets.all_keys
    market_id_present = "marketId" in bets.all_keys
    probability_after_present = "probabilityAfter" in bets.all_keys

    report = [
        "# Manifold Dump Field Map",
        "",
        "Generated by `scripts/inspect_dump_schema.py`.",
        "",
        "## Source Files",
        f"- Markets zip: `{markets.zip_path}` (member: `{markets.member_name}`)",
        f"- Bets zip: `{bets.zip_path}` (member: `{bets.member_name}`)",
        f"- Deterministic seed: `{seed}`",
        f"- Sample size per dump: `{sample_size}`",
        "",
        "## Scan Summary",
        f"- Markets rows scanned: `{markets.total_rows}`",
        f"- Bets rows scanned: `{bets.total_rows}`",
        f"- Markets `contractType` present: `{contract_type_present}`",
        f"- Bets `marketId` present: `{market_id_present}`",
        f"- Bets `probabilityAfter` present: `{probability_after_present}`",
        f"- Top market resolution values (non-null): {top_resolutions}",
        "",
        "## Mapping Table",
        "",
        "### Markets",
        "",
        "| Canonical field | Actual field in dump | Notes |",
        "|---|---|---|",
    ]

    for canonical, actual, note in rendered_markets:
        report.append(f"| {canonical} | `{actual}` | {note} |")

    report.extend(
        [
            "",
            "### Bets",
            "",
            "| Canonical field | Actual field in dump | Notes |",
            "|---|---|---|",
        ]
    )
    for canonical, actual, note in rendered_bets:
        report.append(f"| {canonical} | `{actual}` | {note} |")

    report.extend(
        [
            "",
            f"## Top-Level Keys For {sample_size} Deterministic Random Records",
            "",
            "### Markets sample keys",
            "",
            markdown_code_list(markets.sample_keys),
            "",
            "### Bets sample keys",
            "",
            markdown_code_list(bets.sample_keys),
            "",
            "## Blockers",
        ]
    )

    if blockers:
        report.extend(f"- {line}" for line in blockers)
    else:
        report.append("- None.")

    report.append("")
    return "\n".join(report)


def print_samples(label: str, summary: DumpSummary) -> None:
    print(f"\n{label}: {summary.zip_path}::{summary.member_name}")
    print(f"Rows scanned: {summary.total_rows}")
    print("Top-level keys for deterministic random records:")
    for idx, keys in summary.sample_keys:
        print(f"  row_index={idx}: {', '.join(keys)}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--markets-zip", type=Path, help="Path to markets zip dump")
    parser.add_argument("--bets-zip", type=Path, help="Path to bets zip dump")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docs/manifold_field_map.md"),
        help="Output markdown report path",
    )
    parser.add_argument("--seed", type=int, default=1337, help="Deterministic random seed")
    parser.add_argument("--sample-size", type=int, default=20, help="Reservoir sample size")
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    markets_zip = args.markets_zip or resolve_zip_path(DEFAULT_MARKETS_CANDIDATES, "markets")
    bets_zip = args.bets_zip or resolve_zip_path(DEFAULT_BETS_CANDIDATES, "bets")

    markets_summary = scan_dump(
        zip_path=markets_zip,
        sample_size=args.sample_size,
        seed=args.seed,
        track_resolution=True,
    )
    bets_summary = scan_dump(
        zip_path=bets_zip,
        sample_size=args.sample_size,
        seed=args.seed + 1,
        track_resolution=False,
    )

    print_samples("Markets", markets_summary)
    print_samples("Bets", bets_summary)

    report = build_report(markets_summary, bets_summary, args.seed, args.sample_size)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8")
    print(f"\nWrote report: {args.output}")


if __name__ == "__main__":
    main()
