"""Tests for Core ETF + Selective Stock Rotation V0.2 study script (SP-076)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.requirement("SP-076")
def test_study_script_matrix_outputs_and_reproduction(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    script = repo_root / "scripts" / "core_stock_rotation_study.py"
    assert script.is_file(), "core_stock_rotation_study.py must exist"

    out_dir_1 = tmp_path / "run_1"
    out_dir_2 = tmp_path / "run_2"
    cmd_base = [
        sys.executable,
        str(script),
        "--repo-root",
        str(repo_root),
        "--data-rights-confirmed",
        "--start",
        "2024-01-02",
        "--end",
        "2024-06-28",
        "--fee-bps",
        "5.0",
        "--slippage-bps",
        "5.0",
    ]
    r1 = subprocess.run(
        [*cmd_base, "--execution-id", "test-repro-1", "--output-dir", str(out_dir_1)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert r1.returncode == 0
    r2 = subprocess.run(
        [*cmd_base, "--execution-id", "test-repro-2", "--output-dir", str(out_dir_2)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert r2.returncode == 0

    for fname in (
        "summary.csv",
        "annual_returns.csv",
        "stock_breakdown.csv",
        "canonical_hashes.json",
        "run.json",
        "checksums.json",
    ):
        assert (out_dir_1 / fname).is_file(), f"missing {fname}"

    h1 = json.loads((out_dir_1 / "canonical_hashes.json").read_text())
    h2 = json.loads((out_dir_2 / "canonical_hashes.json").read_text())
    assert h1 == h2

    meta = json.loads((out_dir_1 / "run.json").read_text())
    assert meta["execution_id"] == "test-repro-1"
    assert meta["point_in_time"] == "unverified"
    assert "survivorship_bias" in meta["disclosures"]
