"""Deterministic allocation arithmetic over fixed monthly returns."""

import pytest
from selective_prediction.vard_strategy import strategy_metrics


@pytest.mark.requirement("SP-008")
def test_cagr_drawdown_turnover_and_buy_and_hold_baseline_are_hand_checkable():
    predictions = [
        {
            "target_month": "2020-01",
            "actual": 0.10,
            "accepted_A": False,
            "accepted_B": False,
            "accepted_C": False,
            "accepted_D": False,
            "below_ma120": False,
        },
        {
            "target_month": "2020-02",
            "actual": -0.20,
            "accepted_A": True,
            "accepted_B": True,
            "accepted_C": False,
            "accepted_D": True,
            "below_ma120": True,
        },
        {
            "target_month": "2020-03",
            "actual": 0.25,
            "accepted_A": False,
            "accepted_B": False,
            "accepted_C": True,
            "accepted_D": True,
            "below_ma120": False,
        },
        {
            "target_month": "2020-04",
            "actual": -0.10,
            "accepted_A": True,
            "accepted_B": False,
            "accepted_C": False,
            "accepted_D": False,
            "below_ma120": False,
        },
    ]
    import pandas as pd

    result = strategy_metrics(pd.DataFrame(predictions)).set_index("strategy")

    assert result.loc["D", "months"] == 4
    assert result.loc["D", "defense_count"] == 2
    assert result.loc["D", "coverage"] == 0.5
    assert result.loc["D", "transaction_cost"] == pytest.approx(0.0008)
    assert result.loc["D", "cagr"] == pytest.approx(
        (1.10 * 0.8796 * 1.15 * 0.8996) ** 3 - 1
    )
    assert result.loc["D", "mdd"] == pytest.approx(-0.1204)

    assert result.loc["Buy and Hold", "defense_count"] == 0
    assert result.loc["Buy and Hold", "coverage"] == 0
    assert result.loc["Buy and Hold", "transaction_cost"] == 0
    assert result.loc["Buy and Hold", "cagr"] == pytest.approx(
        (1.10 * 0.80 * 1.25 * 0.90) ** 3 - 1
    )
    assert result.loc["Buy and Hold", "mdd"] == pytest.approx(-0.20)
    assert result.loc["Static 60%", "transaction_cost"] == pytest.approx(0.0004)
    assert result.loc["MA120", "defense_count"] == 1
    assert result.loc["MA120", "coverage"] == 0.25
