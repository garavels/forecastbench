"""Typer CLI for Phase 0 forecastbench contracts."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import pandas as pd
import typer
from rich.console import Console

from forecastbench.constants import (
    EPS,
    HISTORY_FIELDS,
    MAX_SNAPSHOT_GAP_HOURS,
    PREDICTION_OFFSET_DAYS,
    PRIMARY_METRIC,
    SPLIT_RATIOS,
)
from forecastbench.utils.hashing import benchmark_hash, canonical_json_dumps, sha256_file
from forecastbench.utils.io import write_jsonl

app = typer.Typer(help="forecastbench CLI (Phase 0 contract stubs).")
console = Console()


def _iso_now() -> str:
    return datetime.now(UTC).isoformat()


def _benchmark_hash_or_missing() -> str:
    return benchmark_hash(
        questions_path=Path("data/processed/questions.parquet"),
        snapshots_path=Path("data/processed/snapshots.parquet"),
        splits_dir=Path("data/splits"),
    )


def _normalize_out_manifest_path(path: Path) -> Path:
    if path.suffix:
        return path.parent
    return path


def _write_manifest(out_location: Path, payload: dict[str, Any]) -> Path:
    target_dir = _normalize_out_manifest_path(out_location)
    target_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = target_dir / "manifest.json"
    manifest_path.write_bytes(canonical_json_dumps(payload))
    return manifest_path


def _split_manifest_payload(split_dir: Path) -> dict[str, Any]:
    split_hashes: dict[str, str] = {}
    for split_name in ("train.txt", "val.txt", "eval_locked.txt"):
        split_path = split_dir / split_name
        split_hashes[split_name] = sha256_file(split_path) if split_path.exists() else "MISSING"

    return {
        "timestamp": _iso_now(),
        "constants": {
            "prediction_offset_days": PREDICTION_OFFSET_DAYS,
            "max_snapshot_gap_hours": MAX_SNAPSHOT_GAP_HOURS,
            "split_ratios": SPLIT_RATIOS,
            "primary_metric": PRIMARY_METRIC,
            "eps": EPS,
            "history_fields": HISTORY_FIELDS,
        },
        "split_hashes": split_hashes,
    }


@app.command()
def ingest(
    source: Annotated[str, typer.Option("--source", help="Ingestion source identifier.")],
    out: Annotated[Path, typer.Option("--out", help="Output parquet path.")],
) -> None:
    """Phase 0 ingestion stub."""
    out.parent.mkdir(parents=True, exist_ok=True)

    empty_df = pd.DataFrame(
        {
            "question_id": pd.Series(dtype="string"),
            "outcome": pd.Series(dtype="int64"),
            "close_time": pd.Series(dtype="datetime64[ns, UTC]"),
            "snapshot_timestamp": pd.Series(dtype="datetime64[ns, UTC]"),
            "price_t": pd.Series(dtype="float64"),
            "price_24h": pd.Series(dtype="float64"),
            "price_7d": pd.Series(dtype="float64"),
        }
    )
    empty_df.to_parquet(out, index=False)

    benchmark = _benchmark_hash_or_missing()
    manifest = {
        "command": "ingest",
        "timestamp": _iso_now(),
        "inputs": {"source": source},
        "outputs": {"out": str(out)},
        "benchmark_hash": benchmark,
    }
    manifest_path = _write_manifest(out, manifest)

    processed_manifest = Path("data/processed/manifest.json")
    processed_manifest.parent.mkdir(parents=True, exist_ok=True)
    processed_manifest.write_bytes(canonical_json_dumps(manifest))

    console.print(
        f"[green]ingest stub complete[/green] source={source} out={out} manifest={manifest_path}"
    )


@app.command()
def split(
    out: Annotated[Path, typer.Option("--out", help="Output split directory.")],
    strategy: Annotated[
        str, typer.Option("--strategy", help="Split strategy (time only).")
    ] = "time",
) -> None:
    """Phase 0 splitting stub."""
    if strategy != "time":
        raise typer.BadParameter("Phase 0 only supports --strategy time")

    out.mkdir(parents=True, exist_ok=True)
    split_files = [out / "train.txt", out / "val.txt", out / "eval_locked.txt"]
    for split_file in split_files:
        split_file.write_text("", encoding="utf-8")

    splits_manifest_path = out / "splits_manifest.json"
    splits_manifest_payload = _split_manifest_payload(out)
    splits_manifest_path.write_bytes(canonical_json_dumps(splits_manifest_payload))

    benchmark = _benchmark_hash_or_missing()
    manifest = {
        "command": "split",
        "timestamp": _iso_now(),
        "inputs": {"strategy": strategy},
        "outputs": {
            "split_dir": str(out),
            "files": [str(path) for path in split_files],
            "splits_manifest": str(splits_manifest_path),
        },
        "benchmark_hash": benchmark,
    }
    manifest_path = _write_manifest(out, manifest)

    console.print(
        f"[green]split stub complete[/green] out={out} manifest={manifest_path}"
    )


@app.command()
def run(
    split: Annotated[
        str, typer.Option("--split", help="One of train|val|eval_locked.")
    ],
    adapter: Annotated[str, typer.Option("--adapter", help="Adapter identifier.")],
    agent_config: Annotated[
        Path, typer.Option("--agent-config", help="Agent config path.")
    ],
    out: Annotated[
        Path, typer.Option("--out", help="Directory where run_id folder is created.")
    ],
) -> None:
    """Phase 0 run stub."""
    if split not in {"train", "val", "eval_locked"}:
        raise typer.BadParameter("--split must be one of train|val|eval_locked")

    run_id = datetime.now(UTC).strftime("run_%Y%m%dT%H%M%SZ")
    run_dir = out / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    predictions_path = run_dir / "predictions.jsonl"
    write_jsonl(predictions_path, [])

    benchmark = _benchmark_hash_or_missing()
    manifest = {
        "command": "run",
        "timestamp": _iso_now(),
        "inputs": {
            "split": split,
            "adapter": adapter,
            "agent_config": str(agent_config),
        },
        "outputs": {
            "run_id": run_id,
            "run_dir": str(run_dir),
            "predictions": str(predictions_path),
        },
        "benchmark_hash": benchmark,
    }
    manifest_path = _write_manifest(run_dir, manifest)

    console.print(
        "[green]run stub complete[/green] "
        f"run_id={run_id} run_dir={run_dir} manifest={manifest_path}"
    )


@app.command()
def score(
    run: Annotated[Path, typer.Option("--run", help="Run directory path.")],
) -> None:
    """Phase 0 scoring stub."""
    run.mkdir(parents=True, exist_ok=True)

    scores_path = run / "scores.json"
    score_rows_path = run / "score_rows.parquet"

    scores_path.write_bytes(
        canonical_json_dumps(
            {
                "run_id": run.name,
                "n": 0,
                "brier_mean": 0.0,
                "log_loss_mean": 0.0,
                "ece": None,
                "slice_scores": {},
            }
        )
    )

    pd.DataFrame(
        {
            "question_id": pd.Series(dtype="string"),
            "outcome": pd.Series(dtype="int64"),
            "p": pd.Series(dtype="float64"),
            "brier": pd.Series(dtype="float64"),
            "log_loss": pd.Series(dtype="float64"),
            "tags": pd.Series(dtype="object"),
            "meta": pd.Series(dtype="object"),
        }
    ).to_parquet(score_rows_path, index=False)

    benchmark = _benchmark_hash_or_missing()
    manifest = {
        "command": "score",
        "timestamp": _iso_now(),
        "inputs": {"run": str(run)},
        "outputs": {
            "scores": str(scores_path),
            "score_rows": str(score_rows_path),
        },
        "benchmark_hash": benchmark,
    }
    manifest_path = _write_manifest(run, manifest)

    console.print(
        f"[green]score stub complete[/green] run={run} manifest={manifest_path}"
    )


@app.command()
def report(
    run: Annotated[Path, typer.Option("--run", help="Run directory path.")],
) -> None:
    """Phase 0 report stub."""
    run.mkdir(parents=True, exist_ok=True)

    report_path = run / "report.html"
    report_path.write_text(
        """<!doctype html>
<html lang=\"en\"><head><meta charset=\"utf-8\"><title>forecastbench report</title></head>
<body><h1>forecastbench Phase 0 report placeholder</h1></body></html>
""",
        encoding="utf-8",
    )

    benchmark = _benchmark_hash_or_missing()
    manifest = {
        "command": "report",
        "timestamp": _iso_now(),
        "inputs": {"run": str(run)},
        "outputs": {"report": str(report_path)},
        "benchmark_hash": benchmark,
    }
    manifest_path = _write_manifest(run, manifest)

    console.print(
        f"[green]report stub complete[/green] run={run} manifest={manifest_path}"
    )


def main() -> None:
    app()


if __name__ == "__main__":
    main()
