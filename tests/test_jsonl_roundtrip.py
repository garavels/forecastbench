from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from forecastbench.schemas import Forecast
from forecastbench.utils.io import read_jsonl, write_jsonl


def test_jsonl_roundtrip_forecast(tmp_path: Path) -> None:
    output = tmp_path / "predictions.jsonl"
    forecast = Forecast(
        question_id="q-123",
        p=0.42,
        rationale="phase0",
        created_at=datetime(2026, 2, 10, 12, 0, tzinfo=UTC),
        extra={"adapter": "stub"},
    )

    write_jsonl(output, [forecast])
    rows = list(read_jsonl(output))

    assert rows == [forecast.model_dump(mode="json")]
