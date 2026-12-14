"""Acceptance and hand-checked metric tests for SP-052 portfolio evaluation."""

from __future__ import annotations

import importlib
import importlib.util
import math
import statistics
from datetime import date

import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.contracts import (
    ContractValidationError,
    MarketData,
    MarketObservation,
    Prediction,
    PredictionBatch,
    ReliabilityEstimate,
    Selection,
    SelectionStatus,
)
from selective_prediction.portfolio_contracts import (
    CommonEvaluationWindow,
    PortfolioMarketData,
)
from selective_prediction.portfolio_strategy import (
    AllocationPolicyConfig,
    ExecutionConfig,
    MultiAssetBuyAndHoldStrategy,
    MultiAssetPortfolioStrategy,
)

FEATURE = "../features/portfolio-evaluation.feature"


def _portfolio_evaluation():
    spec = importlib.util.find_spec("selective_prediction.portfolio_evaluation")
    assert spec is not None, "multi-asset portfolio evaluator is not implemented"
    return importlib.import_module("selective_prediction.portfolio_evaluation")


def _md(instrument: str, rows: tuple[tuple[date, float], ...]) -> MarketData:
    return MarketData(
        instrument=instrument,
        observations=tuple(MarketObservation(session_date=d, price=p) for d, p in rows),
        source_id="synthetic",
        dataset_id="market-data-daily",
        snapshot_id="syn-snap",
        member=f"assets/{instrument}.csv",
        input_sha256="a" * 64,
        price_field="Close",
        frequency="daily",
        price_unit="USD",
        adjustment_semantics="unadjusted_close",
    )


def _dir_batch(
    instrument: str,
    rows: tuple[tuple[date, int, SelectionStatus], ...],
    *,
    method_id: str = "demo_method",
    variant_id: str = "v1",
) -> PredictionBatch:
    preds, sels = [], []
    for idx, (day, val, status) in enumerate(rows):
        pid = f"{method_id}:{instrument}:{day.isoformat()}:{idx}"
        preds.append(
            Prediction(
                prediction_id=pid,
                instrument=instrument,
                method_id=method_id,
                variant_id=variant_id,
                decision_time=day,
                information_cutoff=day,
                training_cutoff=date(2025, 1, 1),
                target_start=day,
                target_end=None,
                prediction_type="direction",
                prediction_value=val,
                reliability=ReliabilityEstimate("s", 0.9, "score"),
            )
        )
        sels.append(Selection(pid, status, "ok"))
    return PredictionBatch(tuple(preds), tuple(sels))


@scenario(
    FEATURE,
    "Portfolio evaluator computes metrics with explicit calendar annualization and baseline excess return",
)
@pytest.mark.requirement("SP-052")
def test_portfolio_evaluation_and_baseline_comparison():
    pass


@given(
    "a multi-asset strategy result and a comparable Multi-Asset Buy and Hold baseline on the same period",
    target_fixture="eval_pair",
)
def eval_pair():
    days = (
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 6),
        date(2025, 1, 7),
        date(2025, 1, 8),
    )
    pmd = PortfolioMarketData(
        portfolio_id="eval-port",
        assets={
            "AAA": _md(
                "AAA",
                tuple(zip(days, (100.0, 100.0, 110.0, 105.0, 115.0), strict=True)),
            ),
            "BBB": _md(
                "BBB",
                tuple(zip(days, (100.0, 100.0, 95.0, 90.0, 90.0), strict=True)),
            ),
        },
        calendar=days,
        calendar_id="us-equities-syn",
        timezone="America/New_York",
        currency="USD",
        periods_per_year=252,
    )
    win = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={"AAA": date(2025, 1, 1), "BBB": date(2025, 1, 1)},
    )
    bh = MultiAssetBuyAndHoldStrategy(initial_capital=1000.0).run(pmd, win)
    preds = {
        "AAA": _dir_batch("AAA", ((days[0], 1, SelectionStatus.ACCEPTED),)),
        "BBB": _dir_batch("BBB", ((days[0], -1, SelectionStatus.ACCEPTED),)),
    }
    strat = MultiAssetPortfolioStrategy(
        strategy_id="ls_eval_strat",
        initial_capital=1000.0,
        allocation_policy=AllocationPolicyConfig(
            target_weight_per_signal=0.5, allow_short=True
        ),
        execution_config=ExecutionConfig(fee_bps=0.0, slippage_bps=0.0),
    ).run(pmd, win, predictions=preds)
    return strat, bh


@when(
    "PortfolioEvaluator evaluates the strategy and compares it against the baseline",
    target_fixture="eval_outputs",
)
def run_evaluator(eval_pair):
    api = _portfolio_evaluation()
    strat, bh = eval_pair
    evaluator = api.PortfolioEvaluator(risk_free_rate=0.0)
    strat_metrics = evaluator.evaluate(strat)
    bh_metrics = evaluator.evaluate(bh)
    comparison = evaluator.compare_baseline(strat, bh)
    return strat, bh, strat_metrics, bh_metrics, comparison


@then(
    "strategy_id and portfolio_id attribute all metrics accurately and excess return matches independent calculation"
)
def verify_evaluator_outputs(eval_outputs):
    strat, bh, strat_metrics, bh_metrics, comparison = eval_outputs
    by_name = {m.name: m for m in strat_metrics.items}
    assert strat_metrics.schema_version == 1
    assert all(m.strategy_id == "ls_eval_strat" for m in strat_metrics.items)
    assert all(m.portfolio_id == "eval-port" for m in strat_metrics.items)
    assert all(m.method_id == "demo_method" for m in strat_metrics.items)
    assert all(m.variant_id == "v1" for m in strat_metrics.items)

    # Buy and Hold has NO prediction method -> method_id MUST be None (not strategy_id!)
    assert all(m.strategy_id == "buy_and_hold_multi_asset" for m in bh_metrics.items)
    assert all(m.method_id is None for m in bh_metrics.items)

    # Independent hand check of total return, volatility, sharpe, mdd, excess_return
    eq = [s.total_equity for s in strat.snapshots]
    expected_total_ret = eq[-1] / 1000.0 - 1.0
    rets = [eq[i] / eq[i - 1] - 1.0 for i in range(1, len(eq))]
    vol = statistics.stdev(rets) * math.sqrt(252)
    sharpe = (statistics.mean(rets) / statistics.stdev(rets)) * math.sqrt(252)
    assert by_name["total_return"].value == pytest.approx(expected_total_ret)
    assert by_name["annualized_volatility"].value == pytest.approx(vol)
    assert by_name["sharpe"].value == pytest.approx(sharpe)
    assert by_name["trade_count"].value == 2

    bh_ret = bh.snapshots[-1].total_equity / 1000.0 - 1.0
    comp_map = {m.name: m.value for m in comparison.items}
    assert comp_map["excess_return"] == pytest.approx(expected_total_ret - bh_ret)


@pytest.mark.requirement("SP-052")
def test_equity_252_vs_crypto_365_zero_trade_nulls_and_baseline_mismatch():
    api = _portfolio_evaluation()
    # 4 consecutive calendar days (e.g. 24/7 crypto vs equity 252)
    days = (
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 4),
        date(2025, 1, 5),
    )
    prices_a = (100.0, 102.0, 101.0, 104.0)
    prices_b = (100.0, 101.0, 103.0, 102.0)

    def _run_with_ppy(ppy: int, currency: str = "USD"):
        pmd = PortfolioMarketData(
            portfolio_id=f"port-{ppy}",
            assets={
                "AAA": _md("AAA", tuple(zip(days, prices_a, strict=True))),
                "BBB": _md("BBB", tuple(zip(days, prices_b, strict=True))),
            },
            calendar=days,
            calendar_id=f"cal-{ppy}",
            timezone="UTC",
            currency=currency,
            periods_per_year=ppy,
        )
        win = CommonEvaluationWindow(
            start=days[0],
            end=days[-1],
            training_cutoffs={"AAA": date(2025, 1, 1), "BBB": date(2025, 1, 1)},
        )
        return MultiAssetBuyAndHoldStrategy(initial_capital=1000.0, fee_bps=10.0).run(
            pmd, win
        )

    res_252 = _run_with_ppy(252)
    res_365 = _run_with_ppy(365)
    evaluator = api.PortfolioEvaluator()
    m252 = {m.name: m.value for m in evaluator.evaluate(res_252).items}
    m365 = {m.name: m.value for m in evaluator.evaluate(res_365).items}
    assert m365["annualized_volatility"] / m252[
        "annualized_volatility"
    ] == pytest.approx(math.sqrt(365 / 252))
    assert m365["sharpe"] / m252["sharpe"] == pytest.approx(math.sqrt(365 / 252))
    # Fee counted once
    expected_fee = sum(t.fee_amount + t.slippage_amount for t in res_252.trades)
    assert m252["total_transaction_cost"] == pytest.approx(expected_fee)

    # Zero-trade constant equity -> volatility == 0, sharpe == None, calmar == None, mdd == 0
    pmd_zero = PortfolioMarketData(
        portfolio_id="zero-port",
        assets={"AAA": _md("AAA", tuple(zip(days, prices_a, strict=True)))},
        calendar=days,
        calendar_id="cal-252",
        timezone="UTC",
        currency="USD",
        periods_per_year=252,
    )
    win_zero = CommonEvaluationWindow(
        start=days[0], end=days[-1], training_cutoffs={"AAA": date(2025, 1, 1)}
    )
    zero_res = MultiAssetPortfolioStrategy(initial_capital=1000.0).run(
        pmd_zero, win_zero, predictions=None
    )
    mz = {m.name: m.value for m in evaluator.evaluate(zero_res).items}
    assert mz["trade_count"] == 0
    assert mz["total_return"] == 0.0
    assert mz["mdd"] == 0.0
    assert mz["annualized_volatility"] == 0.0
    assert mz["sharpe"] is None
    assert mz["calmar"] is None

    # Mismatched currency baseline comparison must be rejected
    res_usdt = _run_with_ppy(365, currency="USDT")
    with pytest.raises(ContractValidationError, match="currency"):
        evaluator.compare_baseline(res_365, res_usdt)
