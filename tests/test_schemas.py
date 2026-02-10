from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from forecastbench.schemas import Forecast, MarketSnapshot, Question


def test_question_invalid_outcome_raises() -> None:
    with pytest.raises(ValidationError):
        Question(
            question_id="q1",
            title="Will it rain?",
            outcome=2,
            source="test",
            close_time=datetime.now(UTC),
        )


def test_forecast_invalid_probability_raises() -> None:
    with pytest.raises(ValidationError):
        Forecast(
            question_id="q1",
            p=1.1,
            created_at=datetime.now(UTC),
        )


def test_snapshot_invalid_price_raises() -> None:
    with pytest.raises(ValidationError):
        MarketSnapshot(
            question_id="q1",
            timestamp=datetime.now(UTC),
            price=-0.01,
        )
