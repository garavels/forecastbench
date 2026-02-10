from __future__ import annotations

import json

import pandas as pd
import pytest

from forecastbench.features.market_snapshots import (
    parse_snapshot_offsets,
    run_market_snapshot_build,
)

DAY_MS = 24 * 60 * 60 * 1000
HOUR_MS = 60 * 60 * 1000


def test_parse_snapshot_offsets_defaults_and_validation() -> None:
    parsed = parse_snapshot_offsets(None)
    assert parsed == [
        ("30d", 30 * DAY_MS),
        ("7d", 7 * DAY_MS),
        ("1d", DAY_MS),
        ("6h", 6 * HOUR_MS),
        ("1h", HOUR_MS),
    ]

    parsed_custom = parse_snapshot_offsets("1d, 6h")
    assert parsed_custom == [("1d", DAY_MS), ("6h", 6 * HOUR_MS)]

    with pytest.raises(ValueError):
        parse_snapshot_offsets("1w")


def test_run_market_snapshot_build_applies_threshold_and_builds_coverage(tmp_path) -> None:
    questions_path = tmp_path / "questions.parquet"
    timelines_path = tmp_path / "prob_timelines.parquet"
    bettors_path = tmp_path / "bettor_counts.parquet"
    out_path = tmp_path / "market_snapshots.parquet"
    manifest_path = tmp_path / "manifest.snapshots.json"

    close_time_ms = 10 * DAY_MS
    pd.DataFrame(
        {
            "id": ["q1", "q2", "q3"],
            "closeTime": [close_time_ms, close_time_ms, close_time_ms],
        }
    ).to_parquet(questions_path, index=False)

    pd.DataFrame(
        {
            "question_id": ["q1", "q2", "q3"],
            "n_unique_bettors": [5, 4, 3],
        }
    ).to_parquet(bettors_path, index=False)

    pd.DataFrame(
        {
            "question_id": ["q1", "q1", "q2", "q2", "q3"],
            "t_ms": [
                9 * DAY_MS,
                9 * DAY_MS + 18 * HOUR_MS,
                8 * DAY_MS,
                9 * DAY_MS - 1,
                9 * DAY_MS,
            ],
            "p_market": [0.4, 0.6, 0.2, 0.3, 0.8],
        }
    ).to_parquet(timelines_path, index=False)

    result = run_market_snapshot_build(
        questions_path=questions_path,
        timelines_path=timelines_path,
        bettors_path=bettors_path,
        out_path=out_path,
        manifest_path=manifest_path,
        min_unique_bettors=4,
        offsets="30d,1d,6h",
    )

    snapshots = pd.read_parquet(result.snapshots_path)
    rows = snapshots.to_dict(orient="records")
    assert len(rows) == 6

    missing_rows = [row for row in rows if row["offset_name"] == "30d"]
    assert len(missing_rows) == 2
    for row in missing_rows:
        assert pd.isna(row["snapshot_time_ms"])
        assert pd.isna(row["p_market"])

    present_rows = [row for row in rows if row["offset_name"] != "30d"]
    assert present_rows == [
        {
            "question_id": "q1",
            "offset_name": "1d",
            "snapshot_time_ms": 9 * DAY_MS,
            "p_market": 0.4,
        },
        {
            "question_id": "q1",
            "offset_name": "6h",
            "snapshot_time_ms": 9 * DAY_MS + 18 * HOUR_MS,
            "p_market": 0.6,
        },
        {
            "question_id": "q2",
            "offset_name": "1d",
            "snapshot_time_ms": 9 * DAY_MS - 1,
            "p_market": 0.3,
        },
        {
            "question_id": "q2",
            "offset_name": "6h",
            "snapshot_time_ms": 9 * DAY_MS - 1,
            "p_market": 0.3,
        },
    ]

    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert payload["counts"]["questions_dropped_low_unique_bettors"] == 1
    assert payload["counts"]["questions_eligible"] == 2
    assert payload["counts"]["output_rows"] == 6
    assert payload["coverage"] == {
        "30d": {
            "available_markets": 0,
            "total_markets": 2,
            "fraction_available": 0.0,
        },
        "1d": {
            "available_markets": 2,
            "total_markets": 2,
            "fraction_available": 1.0,
        },
        "6h": {
            "available_markets": 2,
            "total_markets": 2,
            "fraction_available": 1.0,
        },
    }
