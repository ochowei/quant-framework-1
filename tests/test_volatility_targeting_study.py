"""Root tests for scripts/volatility_targeting_study.py (SP-062 / VT-B)."""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _require_study_script():
    spec = importlib.util.find_spec("scripts.volatility_targeting_study")
    assert spec is not None, "scripts.volatility_targeting_study is not implemented"
    return importlib.import_module("scripts.volatility_targeting_study")


def test_volatility_targeting_study_matrix_and_dry_run():
    mod = _require_study_script()
    args = mod.parse_args(
        [
            "--profile",
            "all",
            "--exploratory-union",
            "--data-rights-confirmed",
            "--execution-id",
            "vt-test-dry",
            "--dry-run",
        ]
    )
    assert args.profile == "all"
    combos = mod._vt_combinations(
        args.target_volatilities,
        args.lookback_windows,
        args.rebalance_frequencies,
    )
    assert len(combos) == 18  # 3 targets * 3 windows * 2 frequencies per profile
    assert (
        mod.main(
            [
                "--profile",
                "all",
                "--exploratory-union",
                "--data-rights-confirmed",
                "--execution-id",
                "vt-test-dry",
                "--dry-run",
            ]
        )
        == 0
    )


def test_volatility_targeting_study_pairing_helpers():
    mod = _require_study_script()
    vt_row = {
        "strategy": "vt_15_60_monthly",
        "period": "full",
        "mean_actual_nominal_exposure": 1.48,
        "annualized_volatility": 0.21,
        "annualized_twr": 0.16,
        "mdd": -0.25,
    }
    static_rows = [
        {
            "strategy": "base_buy_and_hold",
            "period": "full",
            "mean_actual_nominal_exposure": 1.0,
            "annualized_volatility": 0.18,
            "annualized_twr": 0.12,
            "mdd": -0.30,
        },
        {
            "strategy": "static_50_50_quarterly",
            "period": "full",
            "mean_actual_nominal_exposure": 1.50,
            "annualized_volatility": 0.22,
            "annualized_twr": 0.15,
            "mdd": -0.35,
        },
    ]
    exp_pair = mod._pair_nearest_static(
        vt_row, static_rows, key="mean_actual_nominal_exposure", tolerance=0.10
    )
    assert exp_pair["matched_strategy"] == "static_50_50_quarterly"
    assert exp_pair["within_tolerance"] is True

    risk_pair = mod._pair_nearest_static(
        vt_row, static_rows, key="annualized_volatility", tolerance=0.015
    )
    assert risk_pair["matched_strategy"] == "static_50_50_quarterly"
    assert risk_pair["within_tolerance"] is True
