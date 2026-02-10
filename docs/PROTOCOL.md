# Protocol (Phase 0 Contract)

Phase 0 freezes the benchmark contract only. Implementation begins in Phase 1+.

## Prediction timing

- Single-shot forecasting time is `Tp = close_time - 1 day`.
- In constants: `PREDICTION_OFFSET_DAYS = 1`.

## Snapshot selection rule

- Select the latest market snapshot with `timestamp <= Tp`.
- The selected snapshot must be within 24 hours of `Tp`.
- If no eligible snapshot exists within that 24-hour window, drop the question from that run/split.
- In constants: `MAX_SNAPSHOT_GAP_HOURS = 24`.

## Context fields

Agent context includes market information with short history window fields:

- `price_t`
- `price_24h`
- `price_7d`

These are benchmark inputs for the agent. In Phase 0, the scorer contract is independent of these fields.

## Splits

- Time-based split strategy.
- Ratios: `80/10/10` for train/val/eval_locked.
- In constants: `SPLIT_RATIOS = (0.8, 0.1, 0.1)`.

## Metric

- Primary metric: log loss.
- Clamp probabilities with epsilon before log loss in later phases.
- In constants: `PRIMARY_METRIC = "log_loss"`, `EPS = 1e-6`.

## Data shipping

Processed datasets are expected to be shipped in the repository and/or release artifacts.
