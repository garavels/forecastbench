"""Phase 0 benchmark constants."""

from __future__ import annotations

from typing import Final

PREDICTION_OFFSET_DAYS: Final[int] = 1
MAX_SNAPSHOT_GAP_HOURS: Final[int] = 24
SPLIT_RATIOS: Final[tuple[float, float, float]] = (0.8, 0.1, 0.1)
PRIMARY_METRIC: Final[str] = "log_loss"
EPS: Final[float] = 1e-6
HISTORY_FIELDS: Final[tuple[str, str, str]] = (
    "price_t",
    "price_24h",
    "price_7d",
)
