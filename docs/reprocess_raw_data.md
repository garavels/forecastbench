# Reprocess Raw Manifold Data (Without the 10k Bets Cap)

This runbook explains how to rebuild processed artifacts from raw files, with special focus on avoiding the default `10_000` record cap in bets ingestion.

It assumes you run commands from the repo root:

`/Users/vittoriogaravelli/GitHub/GitHub/forecastbench`

## Why You Saw Low Snapshot Coverage

The current snapshot pipeline can only build snapshots for markets that:

1. exist in `questions.parquet`,
2. have bet history in `prob_timelines.parquet`,
3. pass `--min_unique_bettors` (default `4`).

Your current `manifest.snapshots.json` shows:

- `input_question_rows = 10000`
- `questions_eligible = 347`
- `questions_dropped_low_unique_bettors = 9653`

So coverage over all 10k questions is low even if coverage over eligible markets is high.

## Inputs You Need

- Raw markets dump (file or directory), for example:
  - `data/raw/manifold/manifold-contracts-20240706.json`
  - or zipped/JSONL variants supported by the ingester
- Raw bets dump (file or directory), for example:
  - `data/raw/manifold/bets.json`
  - or zipped/JSONL variants supported by the ingester

## Outputs That Will Be Rebuilt

In `data/processed/`:

- `questions.parquet`
- `questions.jsonl`
- `manifest.markets.json`
- `bettor_counts.parquet`
- `prob_timelines.parquet` (if probability fields exist in bets)
- `manifest.bets.json`
- `market_snapshots.parquet`
- `manifest.snapshots.json`
- `stats.json` (if you run stats generation)

## Step 0: Optional Backup/Clean

If you want a clean rebuild:

```bash
stamp=$(date +%Y%m%d_%H%M%S)
backup_dir="data/processed/backup_${stamp}"
mkdir -p "$backup_dir"
cp -v data/processed/*.parquet data/processed/*.json data/processed/*.jsonl "$backup_dir" 2>/dev/null || true
```

## Optional: Inspect Raw Dump Fields First

This helps confirm the bets dump contains `probAfter` or `probabilityAfter` before expensive processing:

```bash
python scripts/inspect_dump_schema.py \
  --markets-zip data/raw/manifold/manifold-contracts-20240706.json.zip \
  --bets-zip data/raw/manifold/bets.json.zip \
  --output docs/manifold_field_map.md
```

## Step 1: Rebuild Questions From Raw Markets

Important:

- `scripts/ingest_manifold_markets.py` is **not capped by default**.
- It only caps output if you pass `--max_rows`.

Example:

```bash
python scripts/ingest_manifold_markets.py \
  --raw data/raw/manifold/manifold-contracts-20240706.json \
  --out data/processed \
  --liquidity_min 100
```

If `--raw` points to a directory, the script auto-discovers matching market files.

## Step 2: Rebuild Bets Features Without the 10k Cap

Important:

- `scripts/ingest_manifold_bets.py` defaults to `--max_records 10000`.
- If you do nothing, you will reintroduce the cap.

### Option A (recommended): use a very large `--max_records`

```bash
python scripts/ingest_manifold_bets.py \
  --raw data/raw/manifold/bets.json \
  --questions data/processed/questions.parquet \
  --out data/processed \
  --max_records 1000000000
```

Use a value bigger than expected dump size so effectively all records are read.

### Option B (exact uncapped): call ingestion function with `max_records=None`

```bash
python - <<'PY'
from pathlib import Path
from forecastbench.ingest.manifold_bets import run_manifold_bets_ingestion

run_manifold_bets_ingestion(
    raw=Path("data/raw/manifold/bets.json"),
    questions_path=Path("data/processed/questions.parquet"),
    out_dir=Path("data/processed"),
    max_records=None,  # truly uncapped
)
print("bets ingestion complete (uncapped)")
PY
```

## Step 3: Rebuild Market Snapshots

```bash
python scripts/build_market_snapshots.py \
  --questions data/processed/questions.parquet \
  --timelines data/processed/prob_timelines.parquet \
  --bettors data/processed/bettor_counts.parquet \
  --out data/processed/market_snapshots.parquet \
  --manifest data/processed/manifest.snapshots.json \
  --min_unique_bettors 4 \
  --offsets 30d,7d,1d,6h,1h
```

If eligibility is still too low, lower `--min_unique_bettors` (for example `2`) and rebuild snapshots.

## Step 4: Validate Processed Dataset

```bash
python scripts/validate_processed.py --processed data/processed
```

Optional warning threshold:

```bash
python scripts/validate_processed.py --processed data/processed --min_coverage 0.5
```

Notes:

- Current validator hard-fails if snapshot coverage is `< 0.2`.
- Coverage denominator is all questions in `questions.parquet`.

## Step 5: Recompute Stats

```bash
python scripts/compute_stats.py \
  --processed data/processed \
  --out data/processed/stats.json
```

## Step 6: Sanity Check Manifests

Check ingestion counts quickly:

```bash
python - <<'PY'
import json
from pathlib import Path

for name in ["manifest.markets.json", "manifest.bets.json", "manifest.snapshots.json"]:
    path = Path("data/processed") / name
    if path.exists():
        payload = json.loads(path.read_text(encoding="utf-8"))
        print(f"\\n{name}")
        print("inputs:", payload.get("inputs", {}))
        print("counts:", payload.get("counts", {}))
PY
```

What to look for:

- In `manifest.bets.json`, confirm `inputs.max_records` is large (or `null` if uncapped via Python).
- In `manifest.bets.json`, confirm `output_timeline_rows` is substantial.
- In `manifest.snapshots.json`, confirm `questions_eligible` is higher than before and `output_rows_with_snapshot` increases.

## Common Failure Modes

1. `prob_timelines.parquet` missing after bets ingestion
Cause: bets dump lacks `probAfter`/`probabilityAfter`.
Check: `data/processed/manifest.bets.json` and `docs/probability_source_blocker.md`.

2. Snapshot coverage still low
Cause: too few timeline rows joined to question IDs, or too strict `--min_unique_bettors`.
Actions:
- ensure bets ingestion is not capped;
- verify market IDs in bets match `questions.parquet` IDs;
- lower `--min_unique_bettors` and rerun snapshots.

3. Validation fails at `coverage < 0.2`
Cause: by design in `scripts/validate_processed.py`.
Action: increase upstream data/eligibility or adjust validator logic if contract should be coverage over eligible markets only.
