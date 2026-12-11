"""Acceptance and unit tests for SP-054 portfolio evaluation."""

from __future__ import annotations

import math
import statistics
from datetime import date

import pytest
from pytest_bdd import given, scenario, then, when

from selective_prediction.contracts import (
    MarketData,
    MarketObservation,
    PortfolioOutcome,
    PortfolioOutcomeBatch,
)
from selective_prediction.portfolio_data import MultiAssetMarketData
from selective_prediction.portfolio_strategy import MultiAssetBuyAndHoldStrategy


def _asset(instrument: str, pairs: tuple[tuple[date, float], ...]) -> MarketData:
    return MarketData(
        instrument=instrument,
        observations=tuple(
            MarketObservation(session_date=session, price=price)
            for session, price in pairs
        ),
        source_id="test-source",
        dataset_id="market-data-daily",
        snapshot_id="test-snapshot",
        member=f"etfs/{instrument}.csv",
        input_sha256="a" * 64,
        price_field="Adj Close",
        frequency="daily",
        price_unit="USD",
        adjustment_semantics="total_return_proxy",
    )


def _eval_api():
    from selective_prediction import portfolio_evaluation

    return portfolio_evaluation


@scenario(
    "../features/portfolio-evaluation.feature",
    "Evaluate portfolio equity and baseline excess return with explicit attribution",
)
@pytest.mark.requirement("SP-054")
def test_evaluate_portfolio_equity_and_excess_return():
    pass


@given(
    "a PortfolioResultBatch and a baseline PortfolioResultBatch over the same evaluation window",
    target_fixture="eval_inputs",
)
def eval_inputs():
    days = (date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 6))
    md = MultiAssetMarketData(
        assets={
            "SPY": _asset(
                "SPY", ((days[0], 100.0), (days[1], 110.0), (days[2], 121.0))
            ),
            "QQQ": _asset(
                "QQQ", ((days[0], 100.0), (days[1], 100.0), (days[2], 100.0))
            ),
        },
        currency="USD",
    )
    strat = MultiAssetBuyAndHoldStrategy(
        portfolio_id="us_eq",
        strategy_id="active_bh",
        initial_capital=1000.0,
        initial_weights={"SPY": 0.8, "QQQ": 0.2},
    ).run(md)
    base = MultiAssetBuyAndHoldStrategy(
        portfolio_id="us_eq",
        strategy_id="equal_bh",
        initial_capital=1000.0,
        initial_weights={"SPY": 0.5, "QQQ": 0.5},
    ).run(md)
    outcomes = PortfolioOutcomeBatch(
        outcomes=(
            PortfolioOutcome(
                result_id=strat.results[0].result_id,
                target_observed_start=days[0],
                target_observed_end=days[1],
                instrument_returns={"SPY": 0.1, "QQQ": 0.0},
                label_matured_at=days[1],
            ),
            PortfolioOutcome(
                result_id=strat.results[1].result_id,
                target_observed_start=days[1],
                target_observed_end=days[2],
                instrument_returns={"SPY": 0.1, "QQQ": 0.0},
                label_matured_at=days[2],
            ),
        )
    )
    return strat, base, outcomes


@when(
    "PortfolioStrategyEvaluator evaluates both portfolios and computes excess return",
    target_fixture="eval_outputs",
)
def run_eval(eval_inputs):
    api = _eval_api()
    strat, base, outcomes = eval_inputs
    evaluator = api.PortfolioStrategyEvaluator(
        initial_capital=1000.0,
        trading_days_per_year=252,
    )
    strat_metrics = evaluator.evaluate(strat, outcomes)
    base_metrics = evaluator.evaluate_results(base)
    excess = api.excess_return_metric(strat_metrics, base_metrics)
    return strat_metrics, base_metrics, excess


@then(
    "metrics carry strategy_id and portfolio_id attribution with method_id null and match independent calculations"
)
def verify_eval_outputs(eval_outputs):
    strat_metrics, base_metrics, excess = eval_outputs
    by_name = {m.name: m for m in strat_metrics.items}
    assert all(
        m.method_id is None
        and m.strategy_id == "active_bh"
        and m.portfolio_id == "us_eq"
        for m in strat_metrics.items
    )
    assert by_name["total_return"].value == pytest.approx(0.168)
    base_by_name = {m.name: m for m in base_metrics.items}
    assert base_by_name["total_return"].value == pytest.approx(0.105)
    assert excess.value == pytest.approx(0.168 - 0.105)


@pytest.mark.requirement("SP-054")
def test_portfolio_evaluation_annualization_zero_trade_and_hand_calculated_metrics():
    api = _eval_api()
    days = (date(2026, 1, 2), date(2026, 1, 3), date(2026, 1, 4))
    md_crypto = MultiAssetMarketData(
        assets={
            "BTCUSDT": _asset(
                "BTCUSDT", ((days[0], 100.0), (days[1], 110.0), (days[2], 99.0))
            )
        },
        currency="USD",
    )
    res_crypto = MultiAssetBuyAndHoldStrategy(
        portfolio_id="crypto",
        strategy_id="bh_crypto",
        initial_capital=1000.0,
    ).run(md_crypto)
    ev_365 = api.PortfolioStrategyEvaluator(
        initial_capital=1000.0,
        trading_days_per_year=365,
    )
    m_365 = {m.name: m.value for m in ev_365.evaluate_results(res_crypto).items}
    rets = [0.1, -0.1]
    expected_vol = statistics.stdev(rets) * math.sqrt(365)
    assert m_365["annualized_volatility"] == pytest.approx(expected_vol)
    assert m_365["mdd"] == pytest.approx(990.0 / 1100.0 - 1.0)
    assert m_365["trade_count"] == 1

    # Zero-trade constant equity
    md_flat = MultiAssetMarketData(
        assets={"SPY": _asset("SPY", tuple((d, 100.0) for d in days))},
        currency="USD",
    )
    from selective_prediction.portfolio_strategy import SignalPortfolioStrategy

    res_flat = SignalPortfolioStrategy(
        portfolio_id="flat",
        strategy_id="zero_sig",
        initial_capital=1000.0,
    ).run(md_flat, predictions=None)
    m_flat = {m.name: m.value for m in ev_365.evaluate_results(res_flat).items}
    assert m_flat["annualized_volatility"] == pytest.approx(0.0)
    assert m_flat["sharpe"] is None
    assert m_flat["calmar"] is None
    assert m_flat["trade_count"] == 0
