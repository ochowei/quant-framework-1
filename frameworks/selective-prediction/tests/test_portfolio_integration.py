"""End-to-end multi-asset portfolio integration validation (SP-IP04E)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from selective_prediction.adapters import ConfidenceMethod
from selective_prediction.baseline import AlwaysUpMethod
from selective_prediction.data import load_prices, market_data_from_verified_prices
from selective_prediction.interfaces import PredictionRequest
from selective_prediction.portfolio_data import (
    CommonEvaluationWindow,
    InstrumentCutoff,
    MultiAssetMarketData,
)
from selective_prediction.portfolio_evaluation import (
    PortfolioStrategyEvaluator,
    excess_return_metric,
)
from selective_prediction.portfolio_strategy import (
    AllocationPolicy,
    MultiAssetBuyAndHoldStrategy,
    SignalPortfolioStrategy,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DATASET_DIR = REPO_ROOT / "datasets" / "market-data-daily"
MANIFEST = DATASET_DIR / "snapshots" / "yahoo-finance-20261208.yaml"


def _load_etf(symbol: str, *, start: date, end: date):
    member = f"etfs/{symbol}.csv"
    prices, provenance = load_prices(
        DATASET_DIR / "files" / "yahoo-finance-20261208" / member,
        MANIFEST,
        "Adj Close",
        member,
    )
    data = market_data_from_verified_prices(
        prices.loc[(prices.index.date >= start) & (prices.index.date <= end)],
        provenance,
        symbol,
        "Adj Close",
    )
    return replace(
        data,
        price_unit="USD",
        adjustment_semantics="total_return_proxy",
    )


@pytest.mark.requirement("SP-045", "SP-048", "SP-049", "SP-051", "SP-053", "SP-054")
def test_end_to_end_multi_asset_portfolio_over_pinned_snapshot():
    # Use a 4-year slice for fast, deterministic Confidence walk-forward + OOS portfolio evaluation
    slice_start = date(2020, 1, 2)
    oos_start = date(2024, 1, 2)
    oos_end = date(2024, 6, 28)

    spy_full = _load_etf("SPY", start=slice_start, end=oos_end)
    qqq_full = _load_etf("QQQ", start=slice_start, end=oos_end)

    window = CommonEvaluationWindow(
        common_start=oos_start,
        common_end=oos_end,
        instrument_cutoffs={
            "SPY": InstrumentCutoff(
                training_cutoff=date(2023, 12, 29),
                validation_cutoff=date(2023, 12, 29),
            ),
            "QQQ": InstrumentCutoff(
                training_cutoff=date(2023, 12, 29),
                validation_cutoff=date(2023, 12, 29),
            ),
        },
    )
    assert window.common_start == oos_start

    conf = ConfidenceMethod()
    spy_preds = conf.run(
        PredictionRequest(
            market_data=spy_full,
            instrument="SPY",
            settings={"start": oos_start, "end": oos_end, "seed": 42, "quantile": 0.6},
        )
    )
    qqq_preds = conf.run(
        PredictionRequest(
            market_data=qqq_full,
            instrument="QQQ",
            settings={"start": oos_start, "end": oos_end, "seed": 42, "quantile": 0.6},
        )
    )

    spy_oos = _load_etf("SPY", start=oos_start, end=oos_end)
    qqq_oos = _load_etf("QQQ", start=oos_start, end=oos_end)
    multi_oos = MultiAssetMarketData(
        assets={"SPY": spy_oos, "QQQ": qqq_oos},
        currency="USD",
    )

    bh_strategy = MultiAssetBuyAndHoldStrategy(
        portfolio_id="spy_qqq_2024h1",
        initial_capital=100000.0,
        fee_bps=10.0,
    )
    sig_strategy = SignalPortfolioStrategy(
        portfolio_id="spy_qqq_2024h1",
        strategy_id="confidence_portfolio",
        policy=AllocationPolicy(
            max_gross_exposure=1.0,
            max_single_asset_weight=0.6,
            per_instrument_thresholds={"SPY": 0.5, "QQQ": 0.5},
            allow_short=False,
            take_profit_pct={"SPY": 0.08, "QQQ": 0.08},
            max_holding_sessions=10,
            exit_on_reversal=True,
        ),
        initial_capital=100000.0,
        fee_bps=10.0,
    )

    bh_res_1 = bh_strategy.run(multi_oos)
    bh_res_2 = bh_strategy.run(multi_oos)
    sig_res_1 = sig_strategy.run(multi_oos, {"SPY": spy_preds, "QQQ": qqq_preds})
    sig_res_2 = sig_strategy.run(multi_oos, {"SPY": spy_preds, "QQQ": qqq_preds})

    assert bh_res_1.results[-1].total_value == pytest.approx(
        bh_res_2.results[-1].total_value, rel=1e-10
    )
    assert sig_res_1.results[-1].total_value == pytest.approx(
        sig_res_2.results[-1].total_value, rel=1e-10
    )
    assert any(r.turnover > 0 for r in sig_res_1.results)

    evaluator = PortfolioStrategyEvaluator(
        initial_capital=100000.0,
        trading_days_per_year=252,
    )
    bh_metrics = evaluator.evaluate_results(bh_res_1)
    sig_metrics = evaluator.evaluate_results(sig_res_1)
    excess = excess_return_metric(sig_metrics, bh_metrics)
    assert excess.strategy_id == "confidence_portfolio"
    assert excess.portfolio_id == "spy_qqq_2024h1"
    assert excess.method_id is None
    assert excess.value is not None

    # Also verify AlwaysUpMethod composes over the same MultiAssetMarketData
    sessions = [obs.session_date.isoformat() for obs in spy_oos.observations]
    calendar = {
        "id": "nyse-slice",
        "version": "1.0",
        "coverage_start": sessions[0],
        "coverage_end": sessions[-1],
        "sessions": sessions,
    }
    always_up_spy = AlwaysUpMethod().run(
        PredictionRequest(
            market_data=spy_oos,
            instrument="SPY",
            settings={"start": oos_start, "end": oos_end, "calendar": calendar},
        )
    )
    always_up_qqq = AlwaysUpMethod().run(
        PredictionRequest(
            market_data=qqq_oos,
            instrument="QQQ",
            settings={"start": oos_start, "end": oos_end, "calendar": calendar},
        )
    )
    up_res = sig_strategy.run(multi_oos, {"SPY": always_up_spy, "QQQ": always_up_qqq})
    assert len(up_res.results) == len(spy_oos.observations)
