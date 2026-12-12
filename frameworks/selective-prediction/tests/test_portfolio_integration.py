"""End-to-end multi-asset integration acceptance tests (SP-IP04E)."""

from __future__ import annotations

import importlib
import importlib.util
from datetime import date
from pathlib import Path

import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.adapters import ConfidenceMethod
from selective_prediction.baseline import AlwaysUpMethod
from selective_prediction.data import SnapshotDataInput
from selective_prediction.portfolio_contracts import (
    CommonEvaluationWindow,
    PortfolioMarketData,
    collect_portfolio_predictions,
)
from selective_prediction.portfolio_strategy import (
    AllocationPolicyConfig,
    ExecutionConfig,
    MultiAssetBuyAndHoldStrategy,
    MultiAssetPortfolioStrategy,
)

FEATURE = "../features/portfolio-evaluation.feature"
ROOT = Path(__file__).resolve().parents[3]
YAHOO_MANIFEST = (
    ROOT / "datasets/market-data-daily/snapshots/yahoo-finance-20261208.yaml"
)
YAHOO_FILES = ROOT / "datasets/market-data-daily/files/yahoo-finance-20261208"


def _portfolio_evaluation():
    spec = importlib.util.find_spec("selective_prediction.portfolio_evaluation")
    assert spec is not None, "multi-asset portfolio evaluator is not implemented"
    return importlib.import_module("selective_prediction.portfolio_evaluation")


@scenario(
    FEATURE,
    "End-to-end multi-asset workflow runs on verified historical Snapshot data without optional Two-Stage dependencies",
)
@pytest.mark.requirement("SP-046", "SP-048", "SP-050", "SP-051", "SP-052")
def test_end_to_end_verified_snapshot_portfolio():
    pass


@given(
    "verified historical SPY and QQQ Snapshot inputs over a fixed common out-of-sample window",
    target_fixture="real_snapshot_context",
)
def real_snapshot_context():
    loader = SnapshotDataInput(YAHOO_MANIFEST, dataset_id="market-data-daily")
    spy = loader.load(
        YAHOO_FILES / "etfs/SPY.csv",
        instrument="SPY",
        price_field="Close",
        member="etfs/SPY.csv",
    )
    qqq = loader.load(
        YAHOO_FILES / "etfs/QQQ.csv",
        instrument="QQQ",
        price_field="Close",
        member="etfs/QQQ.csv",
    )
    spy_open = loader.load(
        YAHOO_FILES / "etfs/SPY.csv",
        instrument="SPY",
        price_field="Open",
        member="etfs/SPY.csv",
    )
    qqq_open = loader.load(
        YAHOO_FILES / "etfs/QQQ.csv",
        instrument="QQQ",
        price_field="Open",
        member="etfs/QQQ.csv",
    )
    start = date(2024, 1, 2)
    end = date(2024, 1, 31)
    calendar = tuple(
        sorted(
            {
                obs.session_date
                for obs in spy.observations
                if start <= obs.session_date <= end
            }
        )
    )
    pmd = PortfolioMarketData(
        portfolio_id="spy-qqq-engineering-e",
        assets={"SPY": spy, "QQQ": qqq},
        execution_prices={"SPY": spy_open, "QQQ": qqq_open},
        calendar=calendar,
        calendar_id="yahoo-us-equities-2024-01",
        timezone="America/New_York",
        currency="USD",
        periods_per_year=252,
    )
    window = CommonEvaluationWindow(
        start=start,
        end=end,
        training_cutoffs={"SPY": date(2023, 12, 29), "QQQ": date(2023, 12, 29)},
    )
    return pmd, window


@when(
    "Multi-Asset Buy and Hold and a compatible signal-driven portfolio strategy run through the common contracts",
    target_fixture="e2e_results",
)
def run_e2e_real_snapshot(real_snapshot_context):
    api = _portfolio_evaluation()
    pmd, window = real_snapshot_context
    evaluator = api.PortfolioEvaluator()

    # 1. Multi-Asset Buy and Hold baseline (no prediction method required)
    bh_strat = MultiAssetBuyAndHoldStrategy(
        initial_capital=10000.0,
        weights={"SPY": 0.5, "QQQ": 0.5},
        fee_bps=0.0,
    )
    bh_run1 = bh_strat.run(pmd, window)
    bh_run2 = bh_strat.run(pmd, window)
    bh_metrics = evaluator.evaluate(bh_run1)

    # 2. Signal-driven strategy fed by real ConfidenceMethod across SPY & QQQ
    #    Anchor block checkpoint at 2023-12-29 so training_cutoff strictly precedes window.start.
    #    (No two-stage extra required!)
    conf_preds = collect_portfolio_predictions(
        pmd,
        method=ConfidenceMethod(),
        method_settings={
            "start": "2023-12-29",
            "end": window.end.isoformat(),
            "seed": 19,
            "quantile": 0.5,
        },
    )
    dyn_strat = MultiAssetPortfolioStrategy(
        strategy_id="confidence_multi_asset",
        initial_capital=10000.0,
        allocation_policy=AllocationPolicyConfig(
            target_weight_per_signal=0.5,
            max_gross_exposure=1.0,
            max_single_weight=0.5,
            allow_short=False,
        ),
        execution_config=ExecutionConfig(
            max_holding_periods=5,
            holding_unit="trading_sessions",
            fee_bps=5.0,
            execution_price_semantics="next_session_open",
        ),
    )
    dyn_conf = dyn_strat.run(pmd, window, predictions=conf_preds)
    dyn_conf_metrics = evaluator.evaluate(dyn_conf)
    comparison = evaluator.compare_baseline(dyn_conf, bh_run1)

    # 3. Swap prediction method to AlwaysUpMethod without changing dyn_strat
    cal_dict = {
        "id": pmd.calendar_id,
        "version": "1",
        "coverage_start": window.start.isoformat(),
        "coverage_end": "2024-02-01",
        "sessions": [*(d.isoformat() for d in pmd.calendar), "2024-02-01"],
    }
    trimmed_assets = {}
    for inst, md in pmd.assets.items():
        trimmed_assets[inst] = type(md)(
            instrument=md.instrument,
            observations=tuple(
                o
                for o in md.observations
                if window.start <= o.session_date <= window.end
            ),
            source_id=md.source_id,
            dataset_id=md.dataset_id,
            snapshot_id=md.snapshot_id,
            member=md.member,
            input_sha256=md.input_sha256,
            price_field=md.price_field,
            frequency=md.frequency,
            price_unit=md.price_unit,
            adjustment_semantics=md.adjustment_semantics,
        )
    pmd_trimmed = PortfolioMarketData(
        portfolio_id=pmd.portfolio_id,
        assets=trimmed_assets,
        execution_prices=pmd.execution_prices,
        calendar=pmd.calendar,
        calendar_id=pmd.calendar_id,
        timezone=pmd.timezone,
        currency=pmd.currency,
        periods_per_year=pmd.periods_per_year,
    )
    au_preds = collect_portfolio_predictions(
        pmd_trimmed,
        method=AlwaysUpMethod(),
        method_settings={
            "start": window.start,
            "end": window.end,
            "calendar": cal_dict,
        },
    )
    dyn_au = dyn_strat.run(pmd, window, predictions=au_preds)
    dyn_au_metrics = evaluator.evaluate(dyn_au)
    return (
        pmd,
        bh_run1,
        bh_run2,
        bh_metrics,
        dyn_conf,
        dyn_conf_metrics,
        dyn_au,
        dyn_au_metrics,
        comparison,
    )


@then(
    "both produce reproducible, independently verified equity curves and attributed portfolio metrics"
)
def verify_e2e_real_snapshot(e2e_results):
    (
        pmd,
        bh_run1,
        bh_run2,
        bh_metrics,
        dyn_conf,
        dyn_conf_metrics,
        dyn_au,
        dyn_au_metrics,
        comparison,
    ) = e2e_results
    # Exact reproducibility on rerun
    assert bh_run1 == bh_run2
    assert pmd.assets["SPY"].dataset_id == "market-data-daily"

    # Independent direct price-ratio check for 50/50 Buy and Hold (entered at first Open, marked at final Close)
    first_day = pmd.calendar[0]
    last_day = pmd.calendar[-1]
    spy_open_0 = {
        o.session_date: o.price for o in pmd.execution_prices["SPY"].observations
    }[first_day]
    qqq_open_0 = {
        o.session_date: o.price for o in pmd.execution_prices["QQQ"].observations
    }[first_day]
    spy_close_T = {o.session_date: o.price for o in pmd.assets["SPY"].observations}[
        last_day
    ]
    qqq_close_T = {o.session_date: o.price for o in pmd.assets["QQQ"].observations}[
        last_day
    ]
    expected_final = 5000.0 * (spy_close_T / spy_open_0) + 5000.0 * (
        qqq_close_T / qqq_open_0
    )
    actual_final = bh_run1.snapshots[-1].total_equity
    assert abs(actual_final - expected_final) <= 1e-8 + 1e-6 * abs(expected_final)

    # Both ConfidenceMethod and AlwaysUpMethod executed trades via the exact same strategy
    assert len(dyn_au.trades) >= 2
    assert dyn_conf.method_id == "confidence"
    assert dyn_au.method_id == "always_up"
    assert all(
        m.strategy_id == "confidence_multi_asset" for m in dyn_conf_metrics.items
    )
    assert all(m.method_id == "confidence" for m in dyn_conf_metrics.items)
    assert all(m.method_id == "always_up" for m in dyn_au_metrics.items)
    assert any(m.name == "excess_return" for m in comparison.items)
    assert any(m.name == "total_return" for m in bh_metrics.items)
