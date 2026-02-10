from __future__ import annotations

from pathlib import Path

import pandas as pd

from forecastbench.ingest.manifold_bets import ingest_manifold_bets, run_manifold_bets_ingestion


def test_ingest_manifold_bets_counts_and_timeline_sorting(caplog) -> None:
    records = [
        {"contractId": "m1", "userId": "u1", "createdTime": 3000, "probAfter": 0.3},
        {"contractId": "m1", "userId": "u2", "createdTime": 1000, "probAfter": 1.2},
        {"contractId": "m1", "userId": "u1", "createdTime": 2000, "probAfter": -0.1},
        {"contractId": "m2", "userId": "u9", "createdTime": 4000, "probAfter": "0.5"},
        {"contractId": "m2", "userId": "u10", "createdTime": None, "probAfter": 0.4},
        {"contractId": "m2", "userId": None, "createdTime": 5000, "probAfter": 0.6},
        {"contractId": "m2", "userId": "u9", "createdTime": 4500, "probAfter": None},
        {"contractId": "mX", "userId": "u3", "createdTime": 6000, "probAfter": 0.7},
        {"marketId": "m3", "userId": "u5", "createdTime": "7000", "probabilityAfter": "0.9"},
        {
            "marketId": "m3",
            "userId": "u6",
            "createdTime": "bad-time",
            "probabilityAfter": "0.2",
        },
    ]

    bettor_counts, timelines, counts, prob_field_seen = ingest_manifold_bets(
        records=records,
        question_ids=["m1", "m2", "m3"],
    )

    assert prob_field_seen is True
    assert counts["timeline_probs_clamped_low"] == 1
    assert counts["timeline_probs_clamped_high"] == 1

    counts_rows = bettor_counts.sort_values("question_id").to_dict(orient="records")
    assert counts_rows == [
        {"question_id": "m1", "n_unique_bettors": 2},
        {"question_id": "m2", "n_unique_bettors": 2},
        {"question_id": "m3", "n_unique_bettors": 2},
    ]

    assert timelines is not None
    timeline_rows = timelines.to_dict(orient="records")
    assert timeline_rows == [
        {"question_id": "m1", "t_ms": 1000, "p_market": 1.0},
        {"question_id": "m1", "t_ms": 2000, "p_market": 0.0},
        {"question_id": "m1", "t_ms": 3000, "p_market": 0.3},
        {"question_id": "m2", "t_ms": 4000, "p_market": 0.5},
        {"question_id": "m2", "t_ms": 5000, "p_market": 0.6},
        {"question_id": "m3", "t_ms": 7000, "p_market": 0.9},
    ]

    assert "Clamped out-of-range probabilities" in caplog.text


def test_run_manifold_bets_writes_blocker_when_probability_field_missing(tmp_path: Path) -> None:
    questions_path = tmp_path / "questions.parquet"
    pd.DataFrame({"id": ["m1", "m2"]}).to_parquet(questions_path, index=False)

    raw_bets_path = tmp_path / "bets.jsonl"
    raw_bets_path.write_text(
        "\n".join(
            [
                '{"contractId":"m1","userId":"u1","createdTime":1}',
                '{"contractId":"m2","userId":"u2","createdTime":2}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "processed"
    blocker_path = tmp_path / "docs" / "probability_source_blocker.md"

    result = run_manifold_bets_ingestion(
        raw=raw_bets_path,
        questions_path=questions_path,
        out_dir=out_dir,
        blocker_path=blocker_path,
    )

    assert result.bettor_counts_path.exists()
    assert result.prob_timelines_path is None
    assert result.blocker_path == blocker_path
    assert blocker_path.exists()

    counts_df = pd.read_parquet(result.bettor_counts_path).sort_values("question_id")
    assert counts_df.to_dict(orient="records") == [
        {"question_id": "m1", "n_unique_bettors": 1},
        {"question_id": "m2", "n_unique_bettors": 1},
    ]


def test_run_manifold_bets_respects_default_max_records_cap(tmp_path: Path) -> None:
    questions_path = tmp_path / "questions.parquet"
    pd.DataFrame({"id": ["m1"]}).to_parquet(questions_path, index=False)

    raw_bets_path = tmp_path / "bets.jsonl"
    lines = [
        (
            '{"contractId":"m1","userId":"u%d","createdTime":%d,"probAfter":0.42}'
            % (idx, idx)
        )
        for idx in range(10_005)
    ]
    raw_bets_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    out_dir = tmp_path / "processed"
    result = run_manifold_bets_ingestion(
        raw=raw_bets_path,
        questions_path=questions_path,
        out_dir=out_dir,
    )

    counts_df = pd.read_parquet(result.bettor_counts_path)
    assert counts_df.to_dict(orient="records") == [
        {"question_id": "m1", "n_unique_bettors": 10_000}
    ]

    assert result.prob_timelines_path is not None
    timeline_df = pd.read_parquet(result.prob_timelines_path)
    assert len(timeline_df) == 10_000
    assert timeline_df.iloc[0].to_dict() == {
        "question_id": "m1",
        "t_ms": 0,
        "p_market": 0.42,
    }
    assert timeline_df.iloc[-1].to_dict() == {
        "question_id": "m1",
        "t_ms": 9_999,
        "p_market": 0.42,
    }
