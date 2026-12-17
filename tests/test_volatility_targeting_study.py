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
    assert exp_pair["paired_within_tolerance"] is True
    assert exp_pair["matched_strategy_within_tolerance"] == "static_50_50_quarterly"

    unmatched = mod._pair_nearest_static(
        vt_row,
        [static_rows[0]],
        key="mean_actual_nominal_exposure",
        tolerance=0.10,
    )
    assert unmatched["within_tolerance"] is False
    assert unmatched["paired_within_tolerance"] is False
    assert unmatched["matched_strategy_within_tolerance"] is None

    risk_pair = mod._pair_nearest_static(
        vt_row, static_rows, key="annualized_volatility", tolerance=0.015
    )
    assert risk_pair["matched_strategy"] == "static_50_50_quarterly"
    assert risk_pair["within_tolerance"] is True


def test_r01_actual_nominal_exposure_from_equity_csv(tmp_path: Path):
    mod = _require_study_script()
    eq_csv = tmp_path / "static_50_50_equity.csv"
    eq_csv.write_text(
        "\n".join(
            [
                "session,total_equity,base_actual_weight,leveraged_actual_weight",
                "2024-01-02,100000,0.50,0.50",
                "2024-01-03,102000,0.45,0.45",
                "2024-01-04,105000,0.40,0.50",
            ]
        ),
        encoding="utf-8",
    )
    # Period 2024-01-02..2024-01-03 with k=2: day1=0.5+2*0.5=1.5, day2=0.45+2*0.45=1.35 -> mean=1.425
    mean_exp = mod._compute_actual_nominal_exposure_from_equity_csv(
        eq_csv,
        leverage_multiple=2.0,
        period_start="2024-01-02",
        period_end="2024-01-03",
    )
    assert abs(mean_exp - 1.425) < 1e-12

