from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd

_MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "validate_processed.py"
_SPEC = importlib.util.spec_from_file_location("validate_processed_module", _MODULE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MODULE
_SPEC.loader.exec_module(_MODULE)
validate_processed = _MODULE.validate_processed


def _write_questions(path: Path, *, ids: list[str]) -> None:
    rows = []
    for idx, question_id in enumerate(ids):
        base = 1_700_000_000_000 + idx * 1_000
        rows.append(
            {
                "id": question_id,
                "title": f"title {question_id}",
                "description": "",
                "createdTime": base,
                "closeTime": base + 100,
                "resolutionTime": base + 200,
                "outcome": idx % 2,
                "liquidity": 100.0,
                "tags": [],
            }
        )
    pd.DataFrame(rows).to_parquet(path, index=False)


def _write_snapshots(path: Path, rows: list[dict[str, object]]) -> None:
    pd.DataFrame(rows).to_parquet(path, index=False)


def test_validate_processed_passes(tmp_path: Path) -> None:
    processed = tmp_path / "processed"
    processed.mkdir()
    ids = ["q1", "q2", "q3"]
    _write_questions(processed / "questions.parquet", ids=ids)
    _write_snapshots(
        processed / "market_snapshots.parquet",
        rows=[
            {
                "question_id": "q1",
                "offset_name": "1d",
                "snapshot_time_ms": 1_700_000_000_050,
                "p_market": 0.2,
            },
            {
                "question_id": "q2",
                "offset_name": "1d",
                "snapshot_time_ms": 1_700_000_001_050,
                "p_market": 0.8,
            },
            {
                "question_id": "q3",
                "offset_name": "1d",
                "snapshot_time_ms": 1_700_000_002_050,
                "p_market": 0.5,
            },
        ],
    )

    result = validate_processed(processed_dir=processed, min_coverage=0.5)
    assert result.passed
    assert result.warnings == []
    assert result.coverage == 1.0


def test_validate_processed_fails_on_duplicate_question_ids(tmp_path: Path) -> None:
    processed = tmp_path / "processed"
    processed.mkdir()
    _write_questions(processed / "questions.parquet", ids=["q1", "q1", "q2"])

    result = validate_processed(processed_dir=processed, min_coverage=0.5)
    assert not result.passed
    assert any("duplicate ids" in message for message in result.errors)


def test_validate_processed_fails_on_invalid_snapshot_probability(tmp_path: Path) -> None:
    processed = tmp_path / "processed"
    processed.mkdir()
    _write_questions(processed / "questions.parquet", ids=["q1"])
    _write_snapshots(
        processed / "market_snapshots.parquet",
        rows=[
            {
                "question_id": "q1",
                "offset_name": "1d",
                "snapshot_time_ms": 1_700_000_000_050,
                "p_market": 1.5,
            }
        ],
    )

    result = validate_processed(processed_dir=processed, min_coverage=0.5)
    assert not result.passed
    assert any("p_market outside [0,1]" in message for message in result.errors)


def test_validate_processed_warns_then_fails_on_low_coverage(tmp_path: Path) -> None:
    processed_warn = tmp_path / "processed_warn"
    processed_warn.mkdir()
    warn_ids = [f"q{i}" for i in range(10)]
    _write_questions(processed_warn / "questions.parquet", ids=warn_ids)
    _write_snapshots(
        processed_warn / "market_snapshots.parquet",
        rows=[
            {
                "question_id": "q0",
                "offset_name": "1d",
                "snapshot_time_ms": 1_700_000_000_050,
                "p_market": 0.1,
            },
            {
                "question_id": "q1",
                "offset_name": "1d",
                "snapshot_time_ms": 1_700_000_001_050,
                "p_market": 0.2,
            },
            {
                "question_id": "q2",
                "offset_name": "1d",
                "snapshot_time_ms": 1_700_000_002_050,
                "p_market": 0.3,
            },
        ],
    )

    warn_result = validate_processed(processed_dir=processed_warn, min_coverage=0.5)
    assert warn_result.passed
    assert any("below min_coverage" in message for message in warn_result.warnings)

    processed_fail = tmp_path / "processed_fail"
    processed_fail.mkdir()
    fail_ids = [f"q{i}" for i in range(10)]
    _write_questions(processed_fail / "questions.parquet", ids=fail_ids)
    _write_snapshots(
        processed_fail / "market_snapshots.parquet",
        rows=[
            {
                "question_id": "q0",
                "offset_name": "1d",
                "snapshot_time_ms": 1_700_000_000_050,
                "p_market": 0.1,
            }
        ],
    )

    fail_result = validate_processed(processed_dir=processed_fail, min_coverage=0.5)
    assert not fail_result.passed
    assert any("extremely low" in message for message in fail_result.errors)
