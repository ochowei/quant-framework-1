"""Historical selection must not depend on information after a decision."""

import numpy as np
import pandas as pd
import pytest
from selective_prediction.confidence import confidence
from selective_prediction.evaluation import metrics, risk_coverage
from selective_prediction.vard import VardSettings, vard
from selective_prediction.vard_strategy import strategy_metrics


def _confidence_results(rows):
    realized = rows.dropna(subset=["actual"])
    positive = realized["prediction"].eq(1)
    correct = positive.eq(realized["actual"].gt(0))
    evaluation = metrics(correct, realized["accepted"], positive)
    return evaluation, risk_coverage(correct, realized["confidence"])


@pytest.fixture
def prices():
    dates = pd.bdate_range("2016-01-01", "2021-01-08")
    values = 100 * np.exp(
        np.random.default_rng(2026).normal(0, 0.01, len(dates)).cumsum()
    )
    return pd.Series(values, index=dates)


@pytest.mark.requirement("SP-003")
def test_confidence_thresholds_and_decisions_ignore_later_price_perturbation(prices):
    start, end = "2020-01-02", "2020-12-31"
    baseline = confidence(prices, "XYZ", start, end, seed=17)
    # The first 126-session retraining block ends before this mutation.
    first_block_end = baseline.iloc[125]["decision_date"]
    altered = prices.copy()
    altered.loc[altered.index > first_block_end] *= 4.0
    perturbed = confidence(altered, "XYZ", start, end, seed=17)

    decision_columns = [
        "decision_date",
        "checkpoint",
        "prediction",
        "confidence",
        "model",
        "threshold",
        "accepted",
    ]
    pd.testing.assert_frame_equal(
        baseline.loc[:125, decision_columns],
        perturbed.loc[:125, decision_columns],
    )
    assert baseline["checkpoint"].nunique() >= 2
    assert (
        baseline["accepted"] == (baseline["confidence"] >= baseline["threshold"])
    ).all()


@pytest.mark.requirement("SP-003", "SP-009")
def test_retrospective_risk_coverage_does_not_replace_historical_decisions(prices):
    rows = confidence(prices, "XYZ", "2020-01-02", "2020-04-30", seed=7)
    original_decisions = rows["accepted"].copy()
    realized = rows.dropna(subset=["actual"])
    correct = realized["prediction"].eq(1).eq(realized["actual"].gt(0))
    curve = risk_coverage(correct, realized["confidence"])

    assert curve
    assert rows["accepted"].equals(rows["confidence"] >= rows["threshold"])
    pd.testing.assert_series_equal(original_decisions, rows["accepted"])


@pytest.mark.requirement("SP-004", "SP-005", "SP-007")
def test_vard_predictions_uncertainty_ranks_and_filters_are_future_causal(prices):
    settings = VardSettings(
        iterations=12, ensembles=2, rank_window=2, min_train_rows=252
    )
    baseline = vard(prices, "XYZ", "2020-01-01", "2020-06-30", settings)
    perturb_after = baseline.loc[2, "decision_date"]
    altered = prices.copy()
    altered.loc[altered.index > perturb_after] *= 5.0
    perturbed = vard(altered, "XYZ", "2020-01-01", "2020-06-30", settings)

    causal_columns = [
        "decision_date",
        "checkpoint",
        "training_rows",
        "prediction",
        "aleatoric",
        "epistemic",
        "aleatoric_rank",
        "epistemic_rank",
        "accepted",
        "accepted_A",
        "accepted_B",
        "accepted_C",
        "accepted_D",
    ]
    pd.testing.assert_frame_equal(
        baseline.loc[:2, causal_columns], perturbed.loc[:2, causal_columns]
    )


@pytest.mark.requirement("SP-003", "SP-004", "SP-007")
def test_fixed_seed_repeated_workflows_have_equal_decision_outputs(prices):
    confidence_first = confidence(prices, "XYZ", "2020-01-02", "2020-03-31", seed=42)
    confidence_second = confidence(prices, "XYZ", "2020-01-02", "2020-03-31", seed=42)
    pd.testing.assert_frame_equal(confidence_first, confidence_second)
    confidence_results = [
        _confidence_results(frame) for frame in (confidence_first, confidence_second)
    ]
    assert confidence_results[0] == confidence_results[1]

    settings = VardSettings(
        iterations=12, ensembles=2, rank_window=2, min_train_rows=252, seed=42
    )
    vard_first = vard(prices, "XYZ", "2020-01-01", "2020-03-31", settings)
    vard_second = vard(prices, "XYZ", "2020-01-01", "2020-03-31", settings)
    pd.testing.assert_frame_equal(vard_first, vard_second)
    pd.testing.assert_frame_equal(
        strategy_metrics(vard_first), strategy_metrics(vard_second)
    )


@pytest.mark.requirement("SP-002", "SP-003")
def test_confidence_rejects_insufficient_mature_training_labels():
    dates = pd.bdate_range("2019-01-01", periods=180)
    prices = pd.Series(np.linspace(100, 120, len(dates)), index=dates)

    with pytest.raises(ValueError, match="at least 252 mature labels"):
        confidence(prices, "XYZ", "2019-07-01", "2019-07-31")


@pytest.mark.requirement("SP-004", "SP-007")
def test_vard_rejects_insufficient_mature_training_rows(prices):
    short = prices.loc["2019-01-01":"2020-05-31"]
    settings = VardSettings(
        iterations=12, ensembles=2, rank_window=2, min_train_rows=1000
    )

    with pytest.raises(ValueError, match="insufficient mature training labels"):
        vard(short, "XYZ", "2020-01-01", "2020-01-31", settings)
