"""Tests for scripts/gradual_sma_study.py CLI and matrix generation (SP-064)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import gradual_sma_study as study


def test_parse_args_and_matrix_counts(tmp_path: Path) -> None:
    args = study.parse_args(
        [
            "--repo-root",
            str(Path(__file__).resolve().parents[1]),
            "--exploratory-union",
            "--data-rights-confirmed",
            "--execution-id",
            "test-gsa-matrix",
        ]
    )
    assert args.profile == "all"
    assert args.sma_pairs == ((10, 250), (20, 200))
    assert args.bandwidths == (0.02, 0.05, 0.10)
    assert args.policy_modes == ("gradual", "discrete")
    assert args.rebalance_frequencies == ("daily", "weekly", "monthly")

    combos = study._gsa_combinations(
        args.sma_pairs,
        args.bandwidths,
        args.policy_modes,
        args.rebalance_frequencies,
    )
    # 2 SMA pairs * 3 bandwidths * 2 policies * 3 frequencies = 36 per profile
    # Across 3 profiles primary = 108; plus 2 US profiles 10 bps = 72 -> total 180!
    assert len(combos) == 36
    assert sum(1 for c in combos if c["policy_mode"] == "gradual") == 18
    assert sum(1 for c in combos if c["policy_mode"] == "discrete") == 18


def test_dry_run_outputs_commands(capsys: pytest.CaptureFixture[str]) -> None:
    rc = study.main(
        [
            "--repo-root",
            str(Path(__file__).resolve().parents[1]),
            "--exploratory-union",
            "--dry-run",
            "--execution-id",
            "dry-gsa",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is True
    assert payload["run_count"] == 5  # 3 primary + 2 US 10 bps


def test_script_help_runs() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "scripts.gradual_sma_study", "--help"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "gradual_sma_study" in proc.stdout
