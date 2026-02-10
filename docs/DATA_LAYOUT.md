# Data Layout (Phase 0 Contract)

This document freezes repository paths and file formats. Phase 0 does not implement full ingestion/scoring logic.

## Top-level paths

- `data/raw/`: raw source files (provider exports, dumps).
- `data/processed/`: processed benchmark artifacts shipped in-repo or in release bundles.
- `data/splits/`: split index files and split manifests.
- `runs/{run_id}/`: one folder per benchmark run.

## Processed data format

- Canonical tabular format: Parquet (`.parquet`).
- JSONL is used for line-wise prediction outputs (`predictions.jsonl`).
- JSON is used for manifests and aggregate score files.

## Split files

- `data/splits/train.txt`
- `data/splits/val.txt`
- `data/splits/eval_locked.txt`

Each split file is newline-delimited `question_id` values.

## Manifest files

Each CLI command writes `manifest.json` in its output location with:

- `command`
- `timestamp`
- `inputs`
- `outputs`
- `benchmark_hash`

`split` additionally writes `splits_manifest.json` containing split-file hashes and frozen constants.
