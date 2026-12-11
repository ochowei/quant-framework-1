"""Acceptance and unit tests for SP-051, SP-052, and SP-053."""

from __future__ import annotations

from datetime import date

import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.contracts import (
    MarketData,
    MarketObservation,
    Prediction,
    PredictionBatch,
    ReliabilityEstimate,
    Selection,
    SelectionStatus,
)
from selective_prediction.portfolio_data import MultiAssetMarketData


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


def _portfolio_strategy_api():
    from selective_prediction import portfolio_strategy

    return portfolio_strategy


@scenario(
    "../features/portfolio-strategy.feature",
    "Multi-asset Buy and Hold maintains initial positions without rebalancing",
)
@pytest.mark.requirement("SP-051")
def test_multi_asset_buy_and_hold_no_rebalance():
    pass


@given(
    "verified multi-asset MarketData for two assets with 60 percent and 40 percent initial weights and 1000 capital",
    target_fixture="bh_market_data",
)
def bh_market_data():
    d0, d1 = date(2026, 1, 2), date(2026, 1, 5)
    return MultiAssetMarketData(
        assets={
            "SPY": _asset("SPY", ((d0, 100.0), (d1, 110.0))),
            "QQQ": _asset("QQQ", ((d0, 100.0), (d1, 90.0))),
        },
        currency="USD",
    )


@when(
    "MultiAssetBuyAndHoldStrategy runs over a 10 percent gain and 10 percent loss with zero fees",
    target_fixture="bh_results",
)
def run_bh(bh_market_data):
    api = _portfolio_strategy_api()
    strategy = api.MultiAssetBuyAndHoldStrategy(
        portfolio_id="port_bh",
        initial_capital=1000.0,
        initial_weights={"SPY": 0.6, "QQQ": 0.4},
        fee_bps=0.0,
    )
    return strategy.run(bh_market_data)


@then("terminal portfolio equity equals 1020 with zero rebalancing trades")
def verify_bh(bh_results):
    assert len(bh_results.results) == 2
    assert bh_results.results[0].turnover == pytest.approx(1.0)
    assert bh_results.results[1].turnover == pytest.approx(0.0)
    assert bh_results.results[-1].total_value == pytest.approx(1020.0)


@scenario(
    "../features/portfolio-strategy.feature",
    "Signal portfolio enforces capital competition, take-profit, holding cap, and reversal exit",
)
@pytest.mark.requirement("SP-051", "SP-052")
def test_signal_portfolio_capital_competition_and_exits():
    pass


@given(
    "aligned multi-asset signals competing for limited gross exposure with take-profit, holding cap, and reversal exit",
    target_fixture="competing_inputs",
)
def competing_inputs():
    days = (
        date(2026, 1, 2),
        date(2026, 1, 5),
        date(2026, 1, 6),
        date(2026, 1, 7),
        date(2026, 1, 8),
    )
    market_data = MultiAssetMarketData(
        assets={
            "SPY": _asset(
                "SPY",
                (
                    (days[0], 100.0),
                    (days[1], 100.0),
                    (days[2], 106.0),
                    (days[3], 106.0),
                    (days[4], 106.0),
                ),
            ),
            "QQQ": _asset(
                "QQQ",
                (
                    (days[0], 100.0),
                    (days[1], 100.0),
                    (days[2], 100.0),
                    (days[3], 100.0),
                    (days[4], 100.0),
                ),
            ),
        },
        currency="USD",
    )

    def _pred(pid: str, sym: str, day: date, direction: int, score: float):
        return Prediction(
            prediction_id=pid,
            instrument=sym,
            method_id="test_method",
            variant_id="v1",
            decision_time=day,
            information_cutoff=day,
            training_cutoff=None,
            target_start=day,
            target_end=days[min(days.index(day) + 1, len(days) - 1)],
            prediction_type="direction",
            prediction_value=direction,
            reliability=ReliabilityEstimate("score", score, "unit"),
        )

    preds = {
        "SPY": PredictionBatch(
            predictions=(_pred("s0", "SPY", days[0], 1, 0.9),),
            selections=(Selection("s0", SelectionStatus.ACCEPTED, "ok"),),
        ),
        "QQQ": PredictionBatch(
            predictions=(
                _pred("q0", "QQQ", days[0], 1, 0.7),
                _pred("q1", "QQQ", days[1], -1, 0.8),
            ),
            selections=(
                Selection("q0", SelectionStatus.ACCEPTED, "ok"),
                Selection("q1", SelectionStatus.ACCEPTED, "ok"),
            ),
        ),
    }
    return market_data, preds


@when(
    "SignalPortfolioStrategy executes over synthetic prices",
    target_fixture="signal_portfolio_results",
)
def run_signal_portfolio(competing_inputs):
    api = _portfolio_strategy_api()
    market_data, preds = competing_inputs
    policy = api.AllocationPolicy(
        max_gross_exposure=1.0,
        max_single_asset_weight=0.6,
        per_instrument_thresholds={"SPY": 0.5, "QQQ": 0.5},
        allow_short=True,
        take_profit_pct={"SPY": 0.05},
        max_holding_sessions=2,
        exit_on_reversal=True,
        reverse_immediately=False,
    )
    strategy = api.SignalPortfolioStrategy(
        portfolio_id="port_sig",
        strategy_id="sig_test",
        policy=policy,
        initial_capital=1000.0,
    )
    return strategy.run(market_data, preds)


@then(
    "positions respect exposure caps, exit at the next tradable session without immediate reversal, and reconcile cash and equity"
)
def verify_signal_portfolio(signal_portfolio_results):
    rows = signal_portfolio_results.results
    assert all(row.gross_exposure <= 1.0 + 1e-12 for row in rows)
    # Day 0: signals confirmed at close -> filled at Day 1
    assert rows[0].actual_weights == {"SPY": 0.0, "QQQ": 0.0}
    assert rows[1].actual_weights["SPY"] == pytest.approx(0.6)
    assert rows[1].actual_weights["QQQ"] == pytest.approx(0.4)
    # QQQ reversal at Day 1 exits at Day 2 without immediately flipping short
    assert rows[2].actual_weights["QQQ"] == pytest.approx(0.0)
    # SPY take-profit (+6% >= 5%) triggered at Day 2 close -> exits at Day 3
    assert rows[3].actual_weights["SPY"] == pytest.approx(0.0)
    assert rows[-1].total_value == pytest.approx(1036.0)


@pytest.mark.requirement("SP-051")
def test_buy_and_hold_equal_weights_and_zero_trade_signal_portfolio():
    api = _portfolio_strategy_api()
    d0, d1 = date(2026, 1, 2), date(2026, 1, 5)
    market_data = MultiAssetMarketData(
        assets={
            "SPY": _asset("SPY", ((d0, 100.0), (d1, 100.0))),
            "QQQ": _asset("QQQ", ((d0, 100.0), (d1, 100.0))),
        },
        currency="USD",
    )
    bh = api.MultiAssetBuyAndHoldStrategy(portfolio_id="eq", initial_capital=1000.0)
    res_bh = bh.run(market_data)
    assert res_bh.results[0].target_weights == {"SPY": 0.5, "QQQ": 0.5}

    sig = api.SignalPortfolioStrategy(
        portfolio_id="zero",
        strategy_id="zero_trade",
        policy=api.AllocationPolicy(
            per_instrument_thresholds={"SPY": 0.99, "QQQ": 0.99}
        ),
        initial_capital=1000.0,
    )
    res_zero = sig.run(market_data, predictions=None)
    assert all(r.turnover == 0.0 and r.total_value == 1000.0 for r in res_zero.results)


@pytest.mark.requirement("SP-052")
def test_overlapping_signals_do_not_exceed_caps():
    api = _portfolio_strategy_api()
    days = (date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 6))
    market_data = MultiAssetMarketData(
        assets={"SPY": _asset("SPY", tuple((d, 100.0) for d in days))},
        currency="USD",
    )
    preds = {
        "SPY": PredictionBatch(
            predictions=(
                Prediction(
                    prediction_id="p0",
                    instrument="SPY",
                    method_id="m",
                    variant_id="v",
                    decision_time=days[0],
                    information_cutoff=days[0],
                    training_cutoff=None,
                    target_start=days[0],
                    target_end=days[1],
                    prediction_type="direction",
                    prediction_value=1,
                    reliability=ReliabilityEstimate("s", 0.9, "u"),
                ),
                Prediction(
                    prediction_id="p1",
                    instrument="SPY",
                    method_id="m",
                    variant_id="v",
                    decision_time=days[1],
                    information_cutoff=days[1],
                    training_cutoff=None,
                    target_start=days[1],
                    target_end=days[2],
                    prediction_type="direction",
                    prediction_value=1,
                    reliability=ReliabilityEstimate("s", 0.9, "u"),
                ),
            ),
            selections=(
                Selection("p0", SelectionStatus.ACCEPTED, "ok"),
                Selection("p1", SelectionStatus.ACCEPTED, "ok"),
            ),
        )
    }
    sig = api.SignalPortfolioStrategy(
        portfolio_id="cap",
        strategy_id="cap_test",
        policy=api.AllocationPolicy(
            max_single_asset_weight=0.5, max_gross_exposure=1.0
        ),
        initial_capital=1000.0,
    )
    res = sig.run(market_data, preds)
    assert all(r.gross_exposure <= 0.5 + 1e-12 for r in res.results)


@pytest.mark.requirement("SP-053")
def test_short_collateral_fees_slippage_and_next_session_execution():
    api = _portfolio_strategy_api()
    days = (date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 6))
    market_data = MultiAssetMarketData(
        assets={
            "BTCUSDT": _asset(
                "BTCUSDT",
                ((days[0], 100.0), (days[1], 100.0), (days[2], 90.0)),
            )
        },
        currency="USD",
    )
    preds = {
        "BTCUSDT": PredictionBatch(
            predictions=(
                Prediction(
                    prediction_id="b0",
                    instrument="BTCUSDT",
                    method_id="m",
                    variant_id="v",
                    decision_time=days[0],
                    information_cutoff=days[0],
                    training_cutoff=None,
                    target_start=days[0],
                    target_end=days[1],
                    prediction_type="direction",
                    prediction_value=-1,
                    reliability=ReliabilityEstimate("s", 0.9, "u"),
                ),
            ),
            selections=(Selection("b0", SelectionStatus.ACCEPTED, "ok"),),
        )
    }
    sig = api.SignalPortfolioStrategy(
        portfolio_id="short_test",
        strategy_id="short_strat",
        policy=api.AllocationPolicy(
            allow_short=True,
            max_single_asset_weight=0.5,
            max_gross_exposure=1.0,
        ),
        initial_capital=1000.0,
        fee_bps=10.0,
    )
    res = sig.run(market_data, preds)
    # Day 0: signal confirmed at close, filled at Day 1 open/close=100 -> -500 notional, fee = 500 * 0.001 = 0.5
    # Day 2: price drops 10% (100 -> 90), short profit = +50, equity = 1000 - 0.5 + 50 = 1049.5
    assert res.results[1].transaction_cost == pytest.approx(0.5)
    assert res.results[2].total_value == pytest.approx(1049.5)
