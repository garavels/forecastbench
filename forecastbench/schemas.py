"""Pydantic schemas for the forecastbench contract."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator


class Question(BaseModel):
    question_id: str
    title: str
    description: str | None = None
    resolution_criteria: str | None = None
    open_time: datetime | None = None
    close_time: datetime | None = None
    resolve_time: datetime | None = None
    outcome: int
    tags: list[str] = Field(default_factory=list)
    source: str
    source_url: str | None = None

    @field_validator("outcome")
    @classmethod
    def validate_outcome(cls, value: int) -> int:
        if value not in (0, 1):
            raise ValueError("outcome must be 0 or 1")
        return value


class MarketSnapshot(BaseModel):
    question_id: str
    timestamp: datetime
    price: float
    volume: float | None = None
    liquidity: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("price")
    @classmethod
    def validate_price(cls, value: float) -> float:
        if not 0.0 <= value <= 1.0:
            raise ValueError("price must be in [0,1]")
        return value


class Forecast(BaseModel):
    question_id: str
    p: float
    rationale: str | None = None
    created_at: datetime
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("p")
    @classmethod
    def validate_probability(cls, value: float) -> float:
        if not 0.0 <= value <= 1.0:
            raise ValueError("p must be in [0,1]")
        return value


class RunConfig(BaseModel):
    run_id: str
    agent_id: str
    adapter: str
    prompt_template_id: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    context_mode: str = Field(
        description="Context mode. Documented option includes 'market_snapshot'."
    )
    split: str
    benchmark_hash: str
    code_hash: str | None = None
    started_at: datetime
    notes: str | None = None


class ScoreRow(BaseModel):
    question_id: str
    outcome: int
    p: float
    brier: float
    log_loss: float
    tags: list[str] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)

    @field_validator("outcome")
    @classmethod
    def validate_outcome(cls, value: int) -> int:
        if value not in (0, 1):
            raise ValueError("outcome must be 0 or 1")
        return value

    @field_validator("p")
    @classmethod
    def validate_probability(cls, value: float) -> float:
        if not 0.0 <= value <= 1.0:
            raise ValueError("p must be in [0,1]")
        return value


class RunScores(BaseModel):
    run_id: str
    n: int
    brier_mean: float
    log_loss_mean: float
    ece: float | None = None
    slice_scores: dict[str, Any] = Field(default_factory=dict)
