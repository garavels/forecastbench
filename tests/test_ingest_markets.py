from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pandas as pd

from forecastbench.ingest.manifold_markets import run_manifold_markets_ingestion
from forecastbench.utils.io import read_jsonl


def test_ingest_manifold_markets_on_sample(tmp_path: Path) -> None:
    raw = Path("data/raw/manifold/sample_markets.jsonl")
    out = tmp_path / "processed"

    result = run_manifold_markets_ingestion(raw=raw, out_dir=out, liquidity_min=100.0)

    assert result.questions_path.exists()
    assert result.questions_jsonl_path.exists()
    assert result.manifest_path.exists()

    frame = pd.read_parquet(result.questions_path)
    assert len(frame) == 35
    assert set(
        ["id", "title", "description", "createdTime", "closeTime", "resolutionTime", "outcome"]
    ).issubset(frame.columns)

    invalid_ids = {
        "market-005",
        "market-006",
        "market-007",
        "market-008",
        "market-009",
        "market-010",
        "market-011",
        "market-012",
        "market-013",
        "market-014",
        "market-015",
        "market-016",
        "market-017",
        "market-018",
        "market-019",
    }
    assert invalid_ids.isdisjoint(set(frame["id"].tolist()))

    assert frame["outcome"].isin([0, 1]).all()
    assert (frame["createdTime"] <= frame["closeTime"]).all()
    assert (frame["closeTime"] <= frame["resolutionTime"]).all()

    sorted_pairs = list(zip(frame["resolutionTime"], frame["id"], strict=True))
    assert sorted_pairs == sorted(sorted_pairs)

    normalized_description = frame.loc[frame["id"] == "market-020", "description"].item()
    assert normalized_description == "Line one\nline two"

    rows = list(read_jsonl(result.questions_jsonl_path))
    assert len(rows) == len(frame)
    assert rows[0]["id"] == frame.iloc[0]["id"]

    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["counts"]["rows_total"] == 50
    assert manifest["counts"]["output_rows"] == 35
    assert manifest["liquidity_filter_applied"] is True
    assert str(raw) in manifest["hashes"]["inputs"]
    assert str(result.questions_path) in manifest["hashes"]["outputs"]


def test_ingest_manifold_script_cli(tmp_path: Path) -> None:
    raw = Path("data/raw/manifold/sample_markets.jsonl")
    out = tmp_path / "processed_cli"

    completed = subprocess.run(
        [
            sys.executable,
            "scripts/ingest_manifold_markets.py",
            "--raw",
            str(raw),
            "--out",
            str(out),
            "--liquidity_min",
            "100",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    assert "ingest complete" in completed.stdout
    assert (out / "questions.parquet").exists()
    assert (out / "questions.jsonl").exists()
    assert (out / "manifest.markets.json").exists()


def test_ingest_from_zip_array_and_cap(tmp_path: Path) -> None:
    source_rows = []
    with Path("data/raw/manifold/sample_markets.jsonl").open("r", encoding="utf-8") as f:
        for line in f:
            source_rows.append(json.loads(line))

    zip_path = tmp_path / "manifold-contracts-test.json.zip"
    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifold-contracts-test.json", json.dumps(source_rows))

    out = tmp_path / "processed_zip"
    result = run_manifold_markets_ingestion(
        raw=zip_path,
        out_dir=out,
        liquidity_min=100.0,
        max_output_rows=10,
    )

    frame = pd.read_parquet(result.questions_path)
    assert len(frame) == 10

    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["inputs"]["max_output_rows"] == 10
    assert manifest["counts"]["rows_dropped_by_cap"] == 25
