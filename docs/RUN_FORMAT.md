# Run Format (Phase 0 Contract)

A run is stored under `runs/{run_id}/`.

## Required files

- `manifest.json`: command metadata for run-related commands.
- `predictions.jsonl`: newline-delimited forecast records (stubbed empty in Phase 0).
- `scores.json`: aggregate metrics output (stub placeholder in Phase 0).
- `score_rows.parquet`: per-question score rows (stub placeholder in Phase 0).
- `report.html`: HTML report artifact (stub placeholder in Phase 0).

## Predictions JSONL record shape

Predictions follow schema `Forecast`:

- `question_id: str`
- `p: float` in `[0, 1]`
- `rationale: str | null`
- `created_at: datetime`
- `extra: object`

## Score row shape

Score rows follow schema `ScoreRow`:

- `question_id: str`
- `outcome: 0 | 1`
- `p: float`
- `brier: float`
- `log_loss: float`
- `tags: list[str]`
- `meta: object`
