"""Acceptance and unit tests for SP-054, SP-055, and SP-056 regime allocation, cash flows, and costs."""

from __future__ import annotations

from datetime import date

import pytest
import selective_prediction.portfolio_strategy as ps_mod
from pytest_bdd import given, scenario, then, when
from selective_prediction.contracts import (
    ContractValidationError,
    MarketData,
    MarketObservation,
)
from selective_prediction.portfolio_contracts import (
    CommonEvaluationWindow,
    PortfolioMarketData,
)
from selective_prediction.regime import (
    RegimeDetectorConfig,
    SmaBandRule,
)

FEATURE = "../features/regime-allocation.feature"


@scenario(
    FEATURE, "A suspended holding defers a rotation without inventing sale proceeds"
)
@pytest.mark.requirement("SP-054")
def test_deferred_rotation_scenario():
    pass


@given(
    "a regime rotation with a temporarily unavailable held instrument",
    target_fixture="deferred_context",
)
def deferred_context():
    days = tuple(date(2025, 1, i) for i in range(2, 9))
    signal = _md(
        "SIG",
        tuple(
            (d, p, 0, 1)
            for d, p in zip(days, (100, 110, 110, 90, 90, 90, 90), strict=True)
        ),
    )
    asset = _md("ETF", tuple((d, 100, 0, 1) for d in days if d not in days[4:6]))
    pmd = PortfolioMarketData(
        "defer", {"SIG": signal, "ETF": asset}, days, "calendar", "UTC", "USD"
    )
    window = CommonEvaluationWindow(
        days[0], days[-1], {"SIG": date(2025, 1, 1), "ETF": date(2025, 1, 1)}
    )
    config = ps_mod.RegimeAllocationConfig(
        detector_config=RegimeDetectorConfig("SIG", (SmaBandRule("sma2", 2),)),
        regime_weights={"all_above": {"ETF": 1}, "all_below": {}, "warmup": {}},
    )
    return (
        pmd,
        window,
        ps_mod.RegimeAllocationStrategy(initial_capital=1000, allocation_config=config),
        days,
    )


@when("the rotation is simulated through resumption", target_fixture="deferred_result")
def run_deferred_rotation(deferred_context):
    pmd, window, strategy, days = deferred_context
    return strategy.run(pmd, window), days


@then("the unavailable instrument is not sold until a valid execution price returns")
def check_no_synthetic_sale(deferred_result):
    result, days = deferred_result
    sales = [trade for trade in result.trades if trade.side == "sell"]
    assert len(sales) == 1
    assert sales[0].execution_date == days[6]
    assert all(s.cash >= 0 for s in result.snapshots)


@then("the deferred trade retains its original decision date")
def check_deferred_decision_date(deferred_result):
    result, days = deferred_result
    sale = next(trade for trade in result.trades if trade.side == "sell")
    assert sale.decision_date == days[3]


@pytest.mark.requirement("SP-054")
def test_new_regime_cancels_pending_exit_before_resumption():
    pmd, window, strategy, days = deferred_context()
    signal = pmd.assets["SIG"]
    from dataclasses import replace

    obs = tuple(
        replace(o, price=120 if o.session_date >= days[4] else o.price)
        for o in signal.observations
    )
    pmd = replace(pmd, assets={**pmd.assets, "SIG": replace(signal, observations=obs)})
    result = strategy.run(pmd, window)
    assert not [t for t in result.trades if t.side == "sell"]
    assert result.snapshots[-1].positions["ETF"].quantity == pytest.approx(10)


@pytest.mark.requirement("SP-054")
def test_unavailable_sale_does_not_allow_gross_exposure_above_limit():
    pmd, window, _, days = deferred_context()
    from dataclasses import replace

    other = _md("OTHER", tuple((d, 100, 0, 1) for d in days))
    pmd = replace(pmd, assets={**pmd.assets, "OTHER": other})
    window = replace(
        window, training_cutoffs={**window.training_cutoffs, "OTHER": date(2025, 1, 1)}
    )
    cfg = ps_mod.RegimeAllocationConfig(
        detector_config=RegimeDetectorConfig("SIG", (SmaBandRule("sma2", 2),)),
        regime_weights={
            "all_above": {"ETF": 0.7},
            "all_below": {"OTHER": 0.7},
            "warmup": {},
        },
        max_gross_exposure=0.7,
    )
    result = ps_mod.RegimeAllocationStrategy(
        initial_capital=1000, allocation_config=cfg
    ).run(pmd, window)
    assert all(s.gross_exposure <= 0.7 + 1e-9 for s in result.snapshots)
    assert not [
        t
        for t in result.trades
        if t.instrument == "OTHER" and t.execution_date in days[4:6]
    ]


@pytest.mark.requirement("SP-048", "SP-054")
def test_snapshot_marks_carried_valuation_as_stale():
    pmd, window, strategy, days = deferred_context()
    result = strategy.run(pmd, window)
    diagnostic = result.snapshots[4].diagnostics["valuation"]["ETF"]
    assert diagnostic == {
        "stale": True,
        "date": days[3].isoformat(),
        "status": "missing_data",
    }


@pytest.mark.requirement("SP-050", "SP-055")
def test_buy_and_hold_preserves_unavailable_asset_contribution():
    days = (date(2025, 2, 3), date(2025, 2, 4), date(2025, 2, 5))
    a = _md("A", tuple((d, 100, 0, 1) for d in days))
    b = _md("B", ((days[0], 100, 0, 1), (days[2], 100, 0, 1)))
    pmd = PortfolioMarketData("dca", {"A": a, "B": b}, days, "test", "UTC", "USD")
    window = CommonEvaluationWindow(
        days[0], days[-1], {"A": date(2025, 2, 2), "B": date(2025, 2, 2)}
    )
    schedule = ps_mod.CashFlowScheduleConfig(
        contribution_amount=200,
        frequency="monthly",
        day_of_month=3,
        non_trading_day_rule="next_trading_day",
    )
    result = ps_mod.MultiAssetBuyAndHoldStrategy(
        initial_capital=1000, weights={"A": 0.5, "B": 0.5}, cash_flow_schedule=schedule
    ).run(pmd, window)
    buys = [t for t in result.trades if t.reason == "cash_flow_buy_and_hold"]
    assert [(t.instrument, t.execution_date, t.notional) for t in buys] == [
        ("A", days[1], 100),
        ("B", days[2], 100),
    ]
    assert all(t.decision_date == days[0] for t in buys)


@pytest.mark.requirement("SP-050", "SP-055", "SP-057")
def test_buy_and_hold_multiple_contributions_survive_suspension_and_oos():
    from selective_prediction.portfolio_evaluation import PortfolioEvaluator

    days = tuple(date(2025, 2, d) for d in (3, 4, 5, 6, 7, 10))
    a = _md("A", tuple((d, 100, 0, 1) for d in days))
    b = _md("B", tuple((d, 100, 0, 1) for d in (days[0], days[4], days[5])))
    pmd = PortfolioMarketData("dca-oos", {"A": a, "B": b}, days, "test", "UTC", "USD")
    window = CommonEvaluationWindow(
        days[0], days[-1], {"A": date(2025, 2, 2), "B": date(2025, 2, 2)}
    )
    schedule = ps_mod.CashFlowScheduleConfig(
        contribution_amount=200,
        frequency="custom_dates",
        custom_dates=(days[0], days[1]),
    )
    result = ps_mod.MultiAssetBuyAndHoldStrategy(
        initial_capital=1000, weights={"A": 0.5, "B": 0.5}, cash_flow_schedule=schedule
    ).run(pmd, window)
    buys_b = [
        t
        for t in result.trades
        if t.instrument == "B" and t.reason == "cash_flow_buy_and_hold"
    ]
    assert [(t.decision_date, t.execution_date, t.notional) for t in buys_b] == [
        (days[0], days[4], 100),
        (days[1], days[5], 100),
    ]
    assert all(s.cash >= 0 for s in result.snapshots)
    assert result.snapshots[-1].total_equity == pytest.approx(1400)
    metrics = {
        m.name: m.value
        for m in PortfolioEvaluator()
        .evaluate(result, period_start=days[2], period_end=days[-1])
        .items
    }
    assert metrics["twr"] == pytest.approx(0)


@pytest.mark.requirement("SP-054", "SP-055", "SP-057")
def test_partial_rotation_across_consecutive_inflows_and_resumption():
    from dataclasses import replace

    from selective_prediction.portfolio_evaluation import PortfolioEvaluator

    pmd, window, _, days = deferred_context()
    other = _md("OTHER", tuple((d, 100, 0, 1) for d in days))
    pmd = replace(pmd, assets={**pmd.assets, "OTHER": other})
    window = replace(
        window, training_cutoffs={**window.training_cutoffs, "OTHER": date(2025, 1, 1)}
    )
    config = ps_mod.RegimeAllocationConfig(
        detector_config=RegimeDetectorConfig("SIG", (SmaBandRule("sma2", 2),)),
        regime_weights={
            "all_above": {"ETF": 0.7},
            "all_below": {"OTHER": 0.7},
            "warmup": {},
        },
        max_gross_exposure=0.7,
    )
    schedule = ps_mod.CashFlowScheduleConfig(
        contribution_amount=100,
        frequency="custom_dates",
        custom_dates=(days[4], days[5]),
    )
    result = ps_mod.RegimeAllocationStrategy(
        initial_capital=1000, allocation_config=config, cash_flow_schedule=schedule
    ).run(pmd, window)
    sales = [t for t in result.trades if t.instrument == "ETF" and t.side == "sell"]
    buys = [t for t in result.trades if t.instrument == "OTHER" and t.side == "buy"]
    assert len(sales) == 1 and sales[0].execution_date == days[6]
    assert any(t.execution_date in days[4:6] for t in buys)
    assert sales[0].decision_date == days[5]
    assert all(s.cash >= 0 and s.gross_exposure <= 0.7 + 1e-9 for s in result.snapshots)
    assert result.snapshots[-1].positions["OTHER"].actual_weight == pytest.approx(0.7)
    assert result.snapshots[-1].total_equity == pytest.approx(1200)
    metrics = {
        m.name: m.value
        for m in PortfolioEvaluator()
        .evaluate(result, period_start=days[4], period_end=days[-1])
        .items
    }
    assert metrics["twr"] == pytest.approx(0)


@pytest.mark.requirement("SP-054", "SP-056")
def test_cost_limited_partial_target_remains_pending_with_original_decision():
    days = tuple(date(2025, 2, d) for d in (3, 4, 5, 6, 7))
    signal = _md(
        "SIG",
        tuple(
            (d, p, 0, 1) for d, p in zip(days, (100, 110, 110, 110, 110), strict=True)
        ),
    )
    a = _md("A", tuple((d, 100, 0, 1) for d in days))
    b = _md("B", tuple((d, 100, 0, 1) for d in days))
    pmd = PortfolioMarketData(
        "cost-partial", {"SIG": signal, "A": a, "B": b}, days, "test", "UTC", "USD"
    )
    window = CommonEvaluationWindow(
        days[0], days[-1], {inst: date(2025, 2, 2) for inst in pmd.assets}
    )
    config = ps_mod.RegimeAllocationConfig(
        detector_config=RegimeDetectorConfig("SIG", (SmaBandRule("sma2", 2),)),
        regime_weights={
            "all_above": {"A": 0.5, "B": 0.5},
            "warmup": {},
            "all_below": {},
        },
    )
    costs = ps_mod.ExecutionConfig(
        per_instrument_costs={"A": ps_mod.InstrumentCostConfig(buy_fee_bps=1000)}
    )
    result = ps_mod.RegimeAllocationStrategy(
        initial_capital=1000, allocation_config=config, execution_config=costs
    ).run(pmd, window)
    retry = [t for t in result.trades if t.execution_date == days[3]]
    assert [(t.instrument, t.side) for t in retry] == [("B", "sell"), ("A", "buy")]
    assert all(t.decision_date == days[1] for t in retry)
    assert all(s.cash >= 0 and s.gross_exposure <= 1 + 1e-9 for s in result.snapshots)
    assert abs(result.snapshots[3].positions["A"].actual_weight - 0.5) < abs(
        result.snapshots[2].positions["A"].actual_weight - 0.5
    )


@pytest.mark.requirement("SP-053", "SP-054", "SP-055", "SP-057")
def test_split_signal_suspension_contribution_and_resumption_integration():
    from datetime import timedelta

    from selective_prediction.portfolio_evaluation import PortfolioEvaluator

    days = tuple(date(2025, 2, 3) + timedelta(days=i) for i in range(7))
    signal = _md(
        "SIG",
        tuple(
            (d, p, 0, 4 if i == 6 else 1)
            for i, (d, p) in enumerate(
                zip(days, (100, 110, 110, 90, 90, 90, 22.5), strict=True)
            )
        ),
    )
    asset = _md(
        "ETF",
        tuple(
            (d, 25 if i == 6 else 100, 0.5 if i == 6 else 0, 4 if i == 6 else 1)
            for i, d in enumerate(days)
            if i not in (4, 5)
        ),
    )
    pmd = PortfolioMarketData(
        "integration", {"SIG": signal, "ETF": asset}, days, "synthetic", "UTC", "USD"
    )
    window = CommonEvaluationWindow(
        days[0], days[-1], {"SIG": date(2025, 2, 2), "ETF": date(2025, 2, 2)}
    )
    detector = RegimeDetectorConfig(
        "SIG", (SmaBandRule("sma2", 2),), split_mode="raw_split_aware"
    )
    allocation = ps_mod.RegimeAllocationConfig(
        detector_config=detector,
        regime_weights={"all_above": {"ETF": 1}, "all_below": {}, "warmup": {}},
    )
    schedule = ps_mod.CashFlowScheduleConfig(
        contribution_amount=100,
        frequency="monthly",
        day_of_month=7,
        non_trading_day_rule="next_trading_day",
    )
    strategy = ps_mod.RegimeAllocationStrategy(
        initial_capital=1000,
        allocation_config=allocation,
        execution_config=ps_mod.ExecutionConfig(
            apply_splits=True, dividend_mode="cash"
        ),
        cash_flow_schedule=schedule,
    )
    result = strategy.run(pmd, window)
    sales = [t for t in result.trades if t.side == "sell"]
    assert len(sales) == 1 and sales[0].execution_date == days[6]
    assert sales[0].quantity_delta == pytest.approx(-40)
    assert sales[0].execution_price == 25
    assert result.snapshots[4].external_cash_flow == 100
    assert result.snapshots[4].diagnostics["valuation"]["ETF"]["stale"] is True
    assert result.snapshots[-1].dividend_income == pytest.approx(20)
    assert result.snapshots[-1].cash == pytest.approx(1120)
    assert result.snapshots[-1].diagnostics["regime_id"] == "all_below"
    metrics = {m.name: m.value for m in PortfolioEvaluator().evaluate(result).items}
    assert metrics["twr"] == pytest.approx(20 / 1100)


def _require_regime_strategy():
    for attr in (
        "InstrumentCostConfig",
        "CashFlowScheduleConfig",
        "RegimeAllocationConfig",
        "RegimeAllocationStrategy",
    ):
        assert hasattr(ps_mod, attr), f"{attr} is not implemented"
    return ps_mod


def _md(
    instrument: str,
    rows: tuple[tuple[date, float, float, float], ...],
    *,
    adjustment_semantics: str = "unadjusted_close",
    price_field: str = "Close",
) -> MarketData:
    return MarketData(
        instrument=instrument,
        observations=tuple(
            MarketObservation(
                session_date=d,
                price=p,
                dividend=div,
                split_ratio=split,
            )
            for d, p, div, split in rows
        ),
        source_id="synthetic",
        dataset_id="market-data-daily",
        snapshot_id="syn-alloc",
        member=f"assets/{instrument}.csv",
        input_sha256="d" * 64,
        price_field=price_field,
        frequency="daily",
        price_unit="USD",
        adjustment_semantics=adjustment_semantics,
    )


@scenario(
    FEATURE,
    "Three-state regime rotation executes sells before buys at next session without unnecessary trades",
)
@pytest.mark.requirement("SP-054")
def test_three_state_regime_rotation():
    pass


@scenario(
    FEATURE,
    "Monthly DCA contributions, dividends, splits, and differentiated costs reconcile exactly",
)
@pytest.mark.requirement("SP-055", "SP-056")
def test_dca_dividends_splits_and_costs():
    pass


@given(
    "a two-asset portfolio with a signal instrument, a base ETF, and a 2x leveraged ETF",
    target_fixture="rotation_context",
)
def rotation_context():
    # Sessions: 2025-01-02 .. 2025-01-13 (8 trading days)
    days = (
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 6),
        date(2025, 1, 7),
        date(2025, 1, 8),  # all_above -> buy LEV at Jan 9 open
        date(2025, 1, 9),  # stays all_above -> no trade on Jan 10
        date(2025, 1, 10),  # partial_above -> sell LEV, buy BASE at Jan 13 open
        date(2025, 1, 13),  # all_below -> sell BASE at Jan 14 open
        date(2025, 1, 14),
    )
    sig_prices = (100.0, 100.0, 100.0, 100.0, 110.0, 106.0, 102.0, 94.0, 95.0)
    base_prices = (100.0, 100.0, 100.0, 100.0, 110.0, 108.0, 105.0, 100.0, 101.0)
    lev_prices = (50.0, 50.0, 50.0, 50.0, 60.0, 58.0, 55.0, 50.0, 51.0)

    sig_md = _md(
        "SIG", tuple((d, p, 0.0, 1.0) for d, p in zip(days, sig_prices, strict=True))
    )
    base_md = _md(
        "BASE", tuple((d, p, 0.0, 1.0) for d, p in zip(days, base_prices, strict=True))
    )
    lev_md = _md(
        "LEV", tuple((d, p, 0.0, 1.0) for d, p in zip(days, lev_prices, strict=True))
    )

    pmd = PortfolioMarketData(
        portfolio_id="rot-port",
        assets={"SIG": sig_md, "BASE": base_md, "LEV": lev_md},
        calendar=days,
        calendar_id="syn-cal",
        timezone="UTC",
        currency="USD",
        periods_per_year=252,
    )
    window = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={
            "SIG": date(2025, 1, 1),
            "BASE": date(2025, 1, 1),
            "LEV": date(2025, 1, 1),
        },
    )
    return pmd, window


@when(
    "RegimeAllocationStrategy runs across all_above, partial_above, and all_below regimes",
    target_fixture="rotation_result",
)
def run_rotation(rotation_context):
    mod = _require_regime_strategy()
    pmd, window = rotation_context
    detector_cfg = RegimeDetectorConfig(
        signal_instrument="SIG",
        rules=(
            SmaBandRule(name="sma3", window=3, buffer_pct=0.02),
            SmaBandRule(name="sma5", window=5, buffer_pct=0.02),
        ),
    )
    alloc_cfg = mod.RegimeAllocationConfig(
        detector_config=detector_cfg,
        regime_weights={
            "warmup": {},
            "all_above": {"LEV": 1.0},
            "partial_above": {"BASE": 1.0},
            "all_below": {},
        },
        max_gross_exposure=1.0,
    )
    exec_cfg = mod.ExecutionConfig(fee_bps=10.0, slippage_bps=5.0)
    strat = mod.RegimeAllocationStrategy(
        strategy_id="three_state_test",
        initial_capital=10000.0,
        allocation_config=alloc_cfg,
        execution_config=exec_cfg,
    )
    return strat.run(pmd, window)


@then("target weights switch between 100% leveraged ETF, 100% base ETF, and 100% cash")
def check_target_weights(rotation_result):
    by_date = {d.decision_date: d for d in rotation_result.decisions}
    assert by_date[date(2025, 1, 2)].target_weights.get("LEV", 0.0) == 0.0
    assert by_date[date(2025, 1, 8)].target_weights["LEV"] == pytest.approx(1.0)
    assert by_date[date(2025, 1, 10)].target_weights["BASE"] == pytest.approx(1.0)
    assert by_date[date(2025, 1, 10)].target_weights.get("LEV", 0.0) == 0.0
    assert by_date[date(2025, 1, 13)].target_weights.get("BASE", 0.0) == 0.0
    assert by_date[date(2025, 1, 13)].target_weights.get("LEV", 0.0) == 0.0


@then("rotation trades execute sells before buys at the next tradable session")
def check_sell_before_buy(rotation_result):
    trades_jan13 = [
        t for t in rotation_result.trades if t.execution_date == date(2025, 1, 13)
    ]
    assert len(trades_jan13) == 2
    assert trades_jan13[0].side == "sell"
    assert trades_jan13[0].instrument == "LEV"
    assert trades_jan13[1].side == "buy"
    assert trades_jan13[1].instrument == "BASE"
    assert all(t.decision_date == date(2025, 1, 10) for t in trades_jan13)


@then("unchanged regime sessions produce zero unnecessary rotation trades")
def check_no_unnecessary_trades(rotation_result):
    # Jan 9 regime is still all_above -> zero trades on Jan 10
    trades_jan10 = [
        t for t in rotation_result.trades if t.execution_date == date(2025, 1, 10)
    ]
    assert trades_jan10 == []


@then(
    "cash never becomes negative and gross exposure never exceeds the configured limit"
)
def check_cash_and_exposure(rotation_result):
    for snap in rotation_result.snapshots:
        assert snap.cash >= -1e-9
        assert snap.gross_exposure <= 1.0 + 1e-6


@given(
    "a deterministic portfolio with monthly DCA contributions, cash dividends, a stock split, and differentiated buy/sell costs",
    target_fixture="dca_context",
)
def dca_context():
    # Jan 1 is holiday, first trading day is Jan 2 (DCA triggers on Jan 2).
    # Feb 1 is Saturday, Feb 2 is Sunday -> next trading day is Feb 3 (DCA triggers on Feb 3).
    days = (
        date(2025, 1, 2),
        date(2025, 1, 3),  # all_above -> buy executes Jan 6
        date(2025, 1, 6),  # initial buy executes
        date(2025, 1, 7),  # dividend 2.0 on ETF_A
        date(2025, 1, 8),  # 2:1 split on ETF_A (price halves from 100 to 50)
        date(2025, 2, 3),  # Feb DCA arrives
        date(2025, 2, 4),  # Feb DCA buy executes
    )
    # Signal crosses above SMA2 on day 1 (100 -> 105)
    sig_rows = tuple(
        (d, 100.0 if i == 0 else 105.0, 0.0, 1.0) for i, d in enumerate(days)
    )
    etf_rows = (
        (days[0], 100.0, 0.0, 1.0),
        (days[1], 100.0, 0.0, 1.0),
        (days[2], 100.0, 0.0, 1.0),
        (days[3], 100.0, 2.0, 1.0),
        (days[4], 50.0, 0.0, 2.0),  # 2-for-1 split
        (days[5], 50.0, 0.0, 1.0),
        (days[6], 50.0, 0.0, 1.0),
    )
    pmd = PortfolioMarketData(
        portfolio_id="dca-port",
        assets={
            "SIG": _md("SIG", sig_rows),
            "ETF_A": _md("ETF_A", etf_rows),
        },
        calendar=days,
        calendar_id="syn-cal",
        timezone="UTC",
        currency="USD",
        periods_per_year=252,
    )
    window = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={"SIG": date(2025, 1, 1), "ETF_A": date(2025, 1, 1)},
    )
    return pmd, window


@when(
    "RegimeAllocationStrategy runs with next_trading_day deferral on a holiday",
    target_fixture="dca_result",
)
def run_dca(dca_context):
    mod = _require_regime_strategy()
    pmd, window = dca_context
    alloc_cfg = mod.RegimeAllocationConfig(
        detector_config=RegimeDetectorConfig(
            signal_instrument="SIG",
            rules=(SmaBandRule(name="sma2", window=2, buffer_pct=0.0),),
        ),
        regime_weights={"all_above": {"ETF_A": 1.0}, "all_below": {}, "warmup": {}},
    )
    exec_cfg = mod.ExecutionConfig(
        buy_fee_bps=10.0,
        sell_fee_bps=14.25,
        min_fee=1.0,
        sell_tax_bps=30.0,
        slippage_bps=5.0,
        dividend_mode="reinvest",
        apply_splits=True,
    )
    cf_cfg = mod.CashFlowScheduleConfig(
        contribution_amount=1000.0,
        frequency="monthly",
        day_of_month=1,
        non_trading_day_rule="next_trading_day",
    )
    strat = mod.RegimeAllocationStrategy(
        strategy_id="dca_test",
        initial_capital=10000.0,
        allocation_config=alloc_cfg,
        execution_config=exec_cfg,
        cash_flow_schedule=cf_cfg,
    )
    return strat.run(pmd, window)


@then(
    "DCA contributions defer to the next tradable session and allocate under the active regime"
)
def check_dca_deferral(dca_result):
    snaps = {s.session_date: s for s in dca_result.snapshots}
    assert snaps[date(2025, 1, 2)].external_cash_flow == pytest.approx(1000.0)
    assert snaps[date(2025, 2, 3)].external_cash_flow == pytest.approx(1000.0)
    assert snaps[date(2025, 2, 4)].cumulative_invested_capital == pytest.approx(12000.0)
    # Feb 3 DCA triggers buy on Feb 4
    feb_trades = [t for t in dca_result.trades if t.execution_date == date(2025, 2, 4)]
    assert len(feb_trades) == 1
    assert feb_trades[0].side == "buy"


@then(
    "dividends and stock splits update cash and position quantities without double-counting"
)
def check_dividends_and_splits(dca_result):
    snaps = {s.session_date: s for s in dca_result.snapshots}
    # Dividend on Jan 7
    assert snaps[date(2025, 1, 7)].dividend_income > 0.0
    # Split on Jan 8 doubled quantity while price halved -> equity stays continuous
    qty_before = snaps[date(2025, 1, 7)].positions["ETF_A"].quantity
    qty_after = snaps[date(2025, 1, 8)].positions["ETF_A"].quantity
    assert qty_after >= qty_before * 2.0 - 1e-6


@then(
    "buy fees, sell fees, minimum fees, sell tax, and slippage are deducted from cash"
)
def check_cost_deduction(dca_result):
    assert len(dca_result.trades) >= 2
    for trade in dca_result.trades:
        assert trade.fee_amount >= 1.0 - 1e-9
        assert trade.slippage_amount > 0.0
        assert trade.tax_amount == 0.0  # buys only in this scenario


@pytest.mark.requirement("SP-055")
def test_reject_dividends_on_total_return_proxy():
    mod = _require_regime_strategy()
    days = (date(2025, 1, 2), date(2025, 1, 3))
    pmd = PortfolioMarketData(
        portfolio_id="trp",
        assets={
            "SPY": _md(
                "SPY",
                ((days[0], 100.0, 1.5, 1.0), (days[1], 101.0, 0.0, 1.0)),
                adjustment_semantics="total_return_proxy",
                price_field="Adj Close",
            )
        },
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=days[0], end=days[1], training_cutoffs={"SPY": date(2025, 1, 1)}
    )
    strat = mod.RegimeAllocationStrategy(
        initial_capital=1000.0,
        allocation_config=mod.RegimeAllocationConfig(
            detector_config=RegimeDetectorConfig(
                signal_instrument="SPY",
                rules=(SmaBandRule(name="sma1", window=1),),
            ),
            regime_weights={"all_above": {"SPY": 1.0}, "all_below": {}, "warmup": {}},
        ),
        execution_config=mod.ExecutionConfig(dividend_mode="cash"),
    )
    with pytest.raises(ContractValidationError, match="total_return_proxy"):
        strat.run(pmd, window)


@pytest.mark.requirement("SP-055")
@pytest.mark.parametrize("semantics", ["split_adjusted", "total_return_proxy"])
def test_split_accounting_rejects_already_adjusted_prices(semantics):
    days = (date(2025, 1, 2), date(2025, 1, 3))
    md = _md(
        "ETF",
        ((days[0], 100, 0, 1), (days[1], 100, 0, 4)),
        adjustment_semantics=semantics,
    )
    pmd = PortfolioMarketData("adjusted", {"ETF": md}, days, "syn", "UTC", "USD")
    window = CommonEvaluationWindow(days[0], days[-1], {"ETF": date(2025, 1, 1)})
    strategy = ps_mod.MultiAssetBuyAndHoldStrategy(
        initial_capital=1000, execution_config=ps_mod.ExecutionConfig(apply_splits=True)
    )
    with pytest.raises(ContractValidationError, match="split"):
        strategy.run(pmd, window)


@pytest.mark.requirement("SP-055")
def test_corporate_action_accounting_rejects_unknown_price_semantics():
    from dataclasses import replace

    days = (date(2025, 1, 2), date(2025, 1, 3))
    md = replace(
        _md("ETF", ((days[0], 100, 0, 1), (days[1], 25, 1, 4))),
        adjustment_semantics=None,
    )
    pmd = PortfolioMarketData("unknown", {"ETF": md}, days, "syn", "UTC", "USD")
    window = CommonEvaluationWindow(days[0], days[-1], {"ETF": date(2025, 1, 1)})
    strategy = ps_mod.MultiAssetBuyAndHoldStrategy(
        initial_capital=1000,
        execution_config=ps_mod.ExecutionConfig(
            apply_splits=True, dividend_mode="cash"
        ),
    )
    with pytest.raises(ContractValidationError, match="semantics"):
        strategy.run(pmd, window)


@pytest.mark.requirement("SP-027", "SP-055")
@pytest.mark.parametrize("strategy_kind", ["buy_hold", "regime"])
@pytest.mark.parametrize("action_kind", ["split", "dividend"])
def test_accounting_rejects_action_observation_available_after_session(
    strategy_kind, action_kind
):
    from dataclasses import replace

    days = (date(2025, 1, 2), date(2025, 1, 3))
    md = _md(
        "ETF",
        (
            (days[0], 100, 0, 1),
            (
                days[1],
                25,
                0.2 if action_kind == "dividend" else 0,
                4 if action_kind == "split" else 1,
            ),
        ),
    )
    md = replace(
        md,
        observations=(
            md.observations[0],
            replace(md.observations[1], available_at=date(2025, 1, 6)),
        ),
    )
    pmd = PortfolioMarketData("late-action", {"ETF": md}, days, "syn", "UTC", "USD")
    window = CommonEvaluationWindow(days[0], days[-1], {"ETF": date(2025, 1, 1)})
    execution = ps_mod.ExecutionConfig(apply_splits=True, dividend_mode="cash")
    if strategy_kind == "buy_hold":
        strategy = ps_mod.MultiAssetBuyAndHoldStrategy(
            initial_capital=1000, execution_config=execution
        )
    else:
        allocation = ps_mod.RegimeAllocationConfig(
            detector_config=RegimeDetectorConfig("ETF", (SmaBandRule("sma1", 1),)),
            regime_weights={"warmup": {}},
        )
        strategy = ps_mod.RegimeAllocationStrategy(
            initial_capital=1000,
            execution_config=execution,
            allocation_config=allocation,
        )
    with pytest.raises(ContractValidationError, match="availability"):
        strategy.run(pmd, window)


@pytest.mark.requirement("SP-055")
def test_future_late_action_does_not_change_prior_accounting():
    from dataclasses import replace

    days = (date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6))
    raw = _md("ETF", tuple((d, 100, 0, 1) for d in days))
    future = replace(
        raw.observations[-1], price=25, split_ratio=4, available_at=date(2025, 1, 7)
    )
    changed = replace(raw, observations=raw.observations[:-1] + (future,))
    window = CommonEvaluationWindow(days[0], days[1], {"ETF": date(2025, 1, 1)})
    strategy = ps_mod.MultiAssetBuyAndHoldStrategy(
        initial_capital=1000, execution_config=ps_mod.ExecutionConfig(apply_splits=True)
    )

    def run(md):
        return strategy.run(
            PortfolioMarketData("future", {"ETF": md}, days, "syn", "UTC", "USD"),
            window,
        )

    assert run(raw).snapshots == run(changed).snapshots


@pytest.mark.requirement("SP-056")
def test_differentiated_sell_tax_and_per_instrument_costs():
    mod = _require_regime_strategy()
    days = (date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6), date(2025, 1, 7))
    pmd = PortfolioMarketData(
        portfolio_id="cost-port",
        assets={
            "SIG": _md(
                "SIG",
                (
                    (days[0], 100.0, 0.0, 1.0),
                    (days[1], 110.0, 0.0, 1.0),
                    (days[2], 80.0, 0.0, 1.0),
                    (days[3], 80.0, 0.0, 1.0),
                ),
            ),
            "ETF": _md(
                "ETF",
                (
                    (days[0], 100.0, 0.0, 1.0),
                    (days[1], 100.0, 0.0, 1.0),
                    (days[2], 100.0, 0.0, 1.0),
                    (days[3], 100.0, 0.0, 1.0),
                ),
            ),
        },
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={"SIG": date(2025, 1, 1), "ETF": date(2025, 1, 1)},
    )
    etf_cost = mod.InstrumentCostConfig(
        buy_fee_bps=10.0,
        sell_fee_bps=20.0,
        min_fee=5.0,
        sell_tax_bps=30.0,
        slippage_bps=0.0,
    )
    strat = mod.RegimeAllocationStrategy(
        initial_capital=10000.0,
        allocation_config=mod.RegimeAllocationConfig(
            detector_config=RegimeDetectorConfig(
                signal_instrument="SIG",
                rules=(SmaBandRule(name="sma2", window=2, buffer_pct=0.01),),
            ),
            regime_weights={"all_above": {"ETF": 1.0}, "all_below": {}, "warmup": {}},
        ),
        execution_config=mod.ExecutionConfig(per_instrument_costs={"ETF": etf_cost}),
    )
    res = strat.run(pmd, window)
    buys = [t for t in res.trades if t.side == "buy"]
    sells = [t for t in res.trades if t.side == "sell"]
    assert len(buys) == 1 and len(sells) == 1
    assert buys[0].tax_amount == 0.0
    assert sells[0].tax_amount == pytest.approx(sells[0].notional * 0.003)
    assert sells[0].fee_amount >= 5.0 - 1e-9
    # Exact cash reconciliation: initial - buy_cost - sell_cost == final_cash
    total_costs = sum(
        t.fee_amount + t.tax_amount + t.slippage_amount for t in res.trades
    )
    assert res.snapshots[-1].total_equity == pytest.approx(10000.0 - total_costs)


@pytest.mark.requirement("SP-054")
def test_partial_rebalance_non_tradable_deferral_and_cost_sizing():
    mod = _require_regime_strategy()
    days = (
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 6),
        date(2025, 1, 7),  # all_above -> target 50% A / 50% B on Jan 8
        date(2025, 1, 8),  # B missing -> A buys, B defers to Jan 9
        date(2025, 1, 9),  # B executes deferred buy; SIG->partial_above (80% A / 20% B)
        date(2025, 1, 10),  # partial rebalance executes (sell B, buy A)
    )
    pmd = PortfolioMarketData(
        portfolio_id="partial-defer",
        assets={
            "SIG": _md(
                "SIG",
                (
                    (days[0], 100.0, 0.0, 1.0),
                    (days[1], 100.0, 0.0, 1.0),
                    (days[2], 100.0, 0.0, 1.0),
                    (days[3], 115.0, 0.0, 1.0),  # all_above
                    (days[4], 115.0, 0.0, 1.0),  # stays all_above
                    (
                        days[5],
                        110.1,
                        0.0,
                        1.0,
                    ),  # below SMA2, above SMA4 -> partial_above
                    (days[6], 110.1, 0.0, 1.0),
                ),
            ),
            "A": _md(
                "A",
                tuple((d, 100.0, 0.0, 1.0) for d in days),
            ),
            "B": _md(
                "B",
                (
                    (days[0], 100.0, 0.0, 1.0),
                    (days[1], 100.0, 0.0, 1.0),
                    (days[2], 100.0, 0.0, 1.0),
                    (days[3], 100.0, 0.0, 1.0),
                    # days[4] (Jan 8) omitted -> non-tradable on Jan 8
                    (days[5], 100.0, 0.0, 1.0),
                    (days[6], 100.0, 0.0, 1.0),
                ),
            ),
        },
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={
            "SIG": date(2025, 1, 1),
            "A": date(2025, 1, 1),
            "B": date(2025, 1, 1),
        },
    )
    strat = mod.RegimeAllocationStrategy(
        initial_capital=10000.0,
        allocation_config=mod.RegimeAllocationConfig(
            detector_config=RegimeDetectorConfig(
                signal_instrument="SIG",
                rules=(
                    SmaBandRule(name="sma2", window=2, buffer_pct=0.02),
                    SmaBandRule(name="sma4", window=4, buffer_pct=0.02),
                ),
            ),
            regime_weights={
                "warmup": {},
                "all_above": {"A": 0.5, "B": 0.5},
                "partial_above": {"A": 0.8, "B": 0.2},
                "all_below": {},
            },
            max_gross_exposure=1.0,
        ),
        execution_config=mod.ExecutionConfig(
            buy_fee_bps=10.0,
            sell_fee_bps=10.0,
            min_fee=5.0,
            sell_tax_bps=10.0,
        ),
    )
    res = strat.run(pmd, window)
    # Jan 8: A buys, B deferred to Jan 9
    jan8_trades = [t for t in res.trades if t.execution_date == date(2025, 1, 8)]
    jan9_trades = [t for t in res.trades if t.execution_date == date(2025, 1, 9)]
    assert [t.instrument for t in jan8_trades] == ["A"]
    assert [t.instrument for t in jan9_trades] == ["B"]
    # Jan 10: partial sell B before partial buy A
    jan10_trades = [t for t in res.trades if t.execution_date == date(2025, 1, 10)]
    assert len(jan10_trades) == 2
    assert jan10_trades[0].side == "sell" and jan10_trades[0].instrument == "B"
    assert jan10_trades[1].side == "buy" and jan10_trades[1].instrument == "A"
    for snap in res.snapshots:
        assert snap.cash >= -1e-9
        assert snap.gross_exposure <= 1.0 + 1e-6


@pytest.mark.requirement("SP-054")
def test_r04_target_weight_not_overwritten_by_actual_weight():
    """R04: PositionState.target_weight must reflect policy target, never overwritten by actual_weight."""
    mod = _require_regime_strategy()
    days = (
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 6),
        date(2025, 1, 7),  # all_above -> target 50% A / 50% B for Jan 8
        date(
            2025, 1, 8
        ),  # B missing -> A buys (with fee -> actual != 0.5), B deferred (actual == 0)
        date(
            2025, 1, 9
        ),  # B executes deferred buy; SIG -> all_below (0% A / 0% B for Jan 10)
        date(2025, 1, 10),  # full exit to 100% cash
    )
    pmd = PortfolioMarketData(
        portfolio_id="r04-weights",
        assets={
            "SIG": _md(
                "SIG",
                (
                    (days[0], 100.0, 0.0, 1.0),
                    (days[1], 100.0, 0.0, 1.0),
                    (days[2], 100.0, 0.0, 1.0),
                    (days[3], 115.0, 0.0, 1.0),  # all_above
                    (days[4], 115.0, 0.0, 1.0),  # stays all_above
                    (days[5], 90.0, 0.0, 1.0),  # all_below
                    (days[6], 90.0, 0.0, 1.0),
                ),
            ),
            "A": _md(
                "A",
                (
                    (days[0], 100.0, 0.0, 1.0),
                    (days[1], 100.0, 0.0, 1.0),
                    (days[2], 100.0, 0.0, 1.0),
                    (days[3], 100.0, 0.0, 1.0),
                    (days[4], 100.0, 0.0, 1.0),
                    (days[5], 120.0, 0.0, 1.0),  # price jump shifts actual weight
                    (days[6], 120.0, 0.0, 1.0),
                ),
            ),
            "B": _md(
                "B",
                (
                    (days[0], 100.0, 0.0, 1.0),
                    (days[1], 100.0, 0.0, 1.0),
                    (days[2], 100.0, 0.0, 1.0),
                    (days[3], 100.0, 0.0, 1.0),
                    # days[4] (Jan 8) omitted -> deferred
                    (days[5], 100.0, 0.0, 1.0),
                    (days[6], 100.0, 0.0, 1.0),
                ),
            ),
        },
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={
            "SIG": date(2025, 1, 1),
            "A": date(2025, 1, 1),
            "B": date(2025, 1, 1),
        },
    )
    strat = mod.RegimeAllocationStrategy(
        initial_capital=10000.0,
        allocation_config=mod.RegimeAllocationConfig(
            detector_config=RegimeDetectorConfig(
                signal_instrument="SIG",
                rules=(
                    SmaBandRule(name="sma2", window=2, buffer_pct=0.02),
                    SmaBandRule(name="sma4", window=4, buffer_pct=0.02),
                ),
            ),
            regime_weights={
                "warmup": {},
                "all_above": {"A": 0.5, "B": 0.5},
                "partial_above": {"A": 1.0},
                "all_below": {},
            },
        ),
        execution_config=mod.ExecutionConfig(buy_fee_bps=50.0, sell_fee_bps=50.0),
    )
    res = strat.run(pmd, window)
    snaps = {s.session_date: s for s in res.snapshots}

    # On Jan 8: target is 0.5 A, 0.5 B. B was deferred -> actual_weight == 0.0, target_weight MUST be 0.5!
    s_jan8 = snaps[date(2025, 1, 8)]
    assert s_jan8.positions["B"].actual_weight == pytest.approx(0.0)
    assert s_jan8.positions["B"].target_weight == pytest.approx(0.5)
    assert s_jan8.positions["A"].target_weight == pytest.approx(0.5)
    assert s_jan8.positions["A"].actual_weight < 0.5  # fee reduced actual weight

    # On Jan 9: A jumped to 120 -> actual_weight != 0.5, target_weight MUST still be 0.5!
    s_jan9 = snaps[date(2025, 1, 9)]
    assert s_jan9.positions["A"].target_weight == pytest.approx(0.5)
    assert s_jan9.positions["A"].actual_weight > 0.5

    # On Jan 10: exited to 100% cash -> target_weight == 0.0, actual_weight == 0.0
    s_jan10 = snaps[date(2025, 1, 10)]
    assert s_jan10.positions["A"].target_weight == pytest.approx(0.0)
    assert s_jan10.positions["A"].actual_weight == pytest.approx(0.0)
    assert s_jan10.positions["B"].target_weight == pytest.approx(0.0)
    assert s_jan10.positions["B"].actual_weight == pytest.approx(0.0)


@pytest.mark.requirement("SP-027", "SP-048", "SP-055")
def test_action_only_split_and_dividend_preserve_suspended_equity():
    from dataclasses import replace

    from selective_prediction import contracts
    from selective_prediction.portfolio_evaluation import PortfolioEvaluator

    event_type = getattr(contracts, "CorporateActionEvent", None)
    assert event_type is not None, "independent corporate action contract is missing"
    days = tuple(date(2025, 1, i) for i in (2, 3, 6, 7, 8))
    asset = _md("ETF", ((days[0], 100, 0, 1), (days[4], 25, 0, 1)))
    events = (
        event_type(
            event_id="split-1",
            effective_session=days[2],
            kind="split",
            value=4.0,
            available_at=days[1],
            source_id="synthetic-actions",
            source_version="1",
            source_sha256="a" * 64,
        ),
        event_type(
            event_id="dividend-1",
            effective_session=days[3],
            kind="cash_dividend",
            value=0.25,
            available_at=days[1],
            source_id="synthetic-actions",
            source_version="1",
            source_sha256="a" * 64,
        ),
    )
    asset = replace(asset, corporate_actions=events)
    pmd = PortfolioMarketData("actions", {"ETF": asset}, days, "test", "UTC", "USD")
    window = CommonEvaluationWindow(days[0], days[-1], {"ETF": date(2025, 1, 1)})
    result = ps_mod.MultiAssetBuyAndHoldStrategy(
        initial_capital=1000,
        weights={"ETF": 1.0},
        execution_config=ps_mod.ExecutionConfig(
            apply_splits=True, dividend_mode="cash"
        ),
    ).run(pmd, window)
    before, split, dividend, resumed = result.snapshots[1:]
    assert before.positions["ETF"].quantity == pytest.approx(10)
    assert split.positions["ETF"].quantity == pytest.approx(40)
    assert split.positions["ETF"].market_price == pytest.approx(25)
    assert split.total_equity == pytest.approx(1000)
    assert dividend.dividend_income == pytest.approx(10)
    assert resumed.total_equity == pytest.approx(1010)
    assert not [t for t in result.trades if t.execution_date in days[1:4]]
    metrics = {
        m.name: m.value
        for m in PortfolioEvaluator()
        .evaluate(result, period_start=days[2], period_end=days[-1])
        .items
    }
    assert metrics["twr"] == pytest.approx(0.01)


@pytest.mark.requirement("SP-054", "SP-055", "SP-056", "SP-057")
@pytest.mark.parametrize("strategy_kind", ["buy_hold", "regime"])
def test_independent_actions_with_inflows_costs_and_oos(strategy_kind):
    from dataclasses import replace
    from datetime import timedelta

    from selective_prediction.contracts import CorporateActionEvent
    from selective_prediction.portfolio_evaluation import PortfolioEvaluator

    days = tuple(date(2025, 2, 3) + timedelta(days=i) for i in range(9))
    signal = _md(
        "SIG",
        tuple(
            (d, 100 + i if i < 3 else (100 + i) / 4, 0, 1)
            for i, d in enumerate(days)
            if i not in (3, 4, 5)
        ),
    )
    asset = _md(
        "ETF",
        tuple(
            (d, 100 if i < 3 else 25, 0, 1)
            for i, d in enumerate(days)
            if i not in (3, 4, 5)
        ),
    )
    actions = tuple(
        CorporateActionEvent(
            event_id=kind,
            effective_session=days[index],
            kind=kind,
            value=value,
            available_at=days[1],
            source_id="synthetic",
            source_version="1",
            source_sha256="a" * 64,
        )
        for kind, index, value in (("split", 3, 4.0), ("cash_dividend", 4, 0.25))
    )
    asset = replace(asset, corporate_actions=actions)
    signal = replace(signal, corporate_actions=actions[:1])
    pmd = PortfolioMarketData(
        "action-oos", {"SIG": signal, "ETF": asset}, days, "synthetic", "UTC", "USD"
    )
    window = CommonEvaluationWindow(
        days[0], days[-1], {"SIG": date(2025, 2, 2), "ETF": date(2025, 2, 2)}
    )
    schedule = ps_mod.CashFlowScheduleConfig(
        contribution_amount=100,
        frequency="custom_dates",
        custom_dates=(days[3], days[4]),
    )
    execution = ps_mod.ExecutionConfig(
        apply_splits=True, dividend_mode="cash", buy_fee_bps=100
    )
    if strategy_kind == "buy_hold":
        strategy = ps_mod.MultiAssetBuyAndHoldStrategy(
            initial_capital=1000,
            weights={"ETF": 1},
            cash_flow_schedule=schedule,
            execution_config=execution,
        )
    else:
        config = ps_mod.RegimeAllocationConfig(
            detector_config=RegimeDetectorConfig(
                "SIG", (SmaBandRule("sma2", 2),), split_mode="raw_split_aware"
            ),
            regime_weights={"warmup": {}, "all_above": {"ETF": 1}, "all_below": {}},
        )
        strategy = ps_mod.RegimeAllocationStrategy(
            initial_capital=1000,
            allocation_config=config,
            cash_flow_schedule=schedule,
            execution_config=execution,
        )
    from selective_prediction.regime import MarketRegimeDetector

    detector = MarketRegimeDetector(
        RegimeDetectorConfig(
            "SIG", (SmaBandRule("sma2", 2),), split_mode="raw_split_aware"
        )
    )
    signals = detector.detect(signal, sessions=days)
    assert signals[2].rule_states["sma2"].sma == pytest.approx(101.5)
    assert signals[3].rule_states["sma2"].sma == pytest.approx(101.5 / 4)
    assert signals[6].rule_states["sma2"].sma == pytest.approx(26)
    result = strategy.run(pmd, window)
    before, split, dividend, resumed = (result.snapshots[i] for i in (2, 3, 4, 6))
    initial_shares = 1000 / 101
    assert before.positions["ETF"].quantity == pytest.approx(initial_shares)
    assert split.positions["ETF"].quantity == pytest.approx(4 * initial_shares)
    assert split.positions["ETF"].market_price == pytest.approx(25)
    assert split.total_equity == pytest.approx(1000 - initial_shares + 100)
    assert dividend.dividend_income == pytest.approx(initial_shares)
    assert dividend.total_equity == pytest.approx(1200)
    assert not [
        t
        for t in result.trades
        if t.instrument == "ETF" and t.execution_date in days[3:6]
    ]
    assert any(
        t.instrument == "ETF" and t.execution_date == days[6] for t in result.trades
    )
    resumed_budget = 100 if strategy_kind == "buy_hold" else 200 + initial_shares
    assert resumed.positions["ETF"].quantity == pytest.approx(
        4 * initial_shares + resumed_budget / (25 * 1.01)
    )
    metrics = {
        m.name: m.value
        for m in PortfolioEvaluator()
        .evaluate(result, period_start=days[3], period_end=days[-1])
        .items
    }
    # Two deferred $100 contributions buy separately for B&H; the regime
    # invests both contributions and the dividend together upon resumption.
    expected_final = (
        1200 - 2 * 100 / 101
        if strategy_kind == "buy_hold"
        else 1200 - (200 + initial_shares) / 101
    )
    assert result.snapshots[-1].total_equity == pytest.approx(expected_final)
    expected_twr = expected_final / (1200 - initial_shares) - 1
    assert metrics["twr"] == pytest.approx(expected_twr)
    future = replace(
        actions[0],
        event_id="future",
        effective_session=days[-1] + timedelta(days=1),
        value=2,
    )
    extended_asset = replace(asset, corporate_actions=actions + (future,))
    extended = strategy.run(
        replace(pmd, assets={**pmd.assets, "ETF": extended_asset}), window
    )
    assert extended.snapshots == result.snapshots
    assert extended.trades == result.trades
    assert {
        m.name: m.value
        for m in PortfolioEvaluator()
        .evaluate(extended, period_start=days[3], period_end=days[-1])
        .items
    } == metrics


@pytest.mark.requirement("SP-048", "SP-053", "SP-055")
@pytest.mark.parametrize("strategy_kind", ["buy_hold", "regime"])
def test_future_adjusted_price_split_cannot_invalidate_past_window(strategy_kind):
    from dataclasses import replace

    from selective_prediction.contracts import CorporateActionEvent

    days = (date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6))
    data = _md(
        "ETF",
        tuple((d, 100 + i, 0, 1) for i, d in enumerate(days)),
        adjustment_semantics="split_adjusted",
    )
    market = PortfolioMarketData(
        "future-action", {"ETF": data}, days, "synthetic", "UTC", "USD"
    )
    window = CommonEvaluationWindow(days[0], days[-1], {"ETF": date(2025, 1, 1)})
    execution = ps_mod.ExecutionConfig(apply_splits=True)
    if strategy_kind == "buy_hold":
        strategy = ps_mod.MultiAssetBuyAndHoldStrategy(
            initial_capital=1000, weights={"ETF": 1}, execution_config=execution
        )
    else:
        config = ps_mod.RegimeAllocationConfig(
            detector_config=RegimeDetectorConfig("ETF", (SmaBandRule("sma2", 2),)),
            regime_weights={"warmup": {}, "all_above": {"ETF": 1}, "all_below": {}},
        )
        strategy = ps_mod.RegimeAllocationStrategy(
            initial_capital=1000, allocation_config=config, execution_config=execution
        )
    baseline = strategy.run(market, window)
    future = CorporateActionEvent(
        event_id="future",
        effective_session=date(2025, 1, 7),
        kind="split",
        value=2,
        source_id="synthetic",
        source_version="1",
        source_sha256="a" * 64,
    )
    with_future = replace(
        market, assets={"ETF": replace(data, corporate_actions=(future,))}
    )
    observed = strategy.run(with_future, window)
    assert observed.snapshots == baseline.snapshots
    assert observed.trades == baseline.trades
    in_window = replace(future, effective_session=days[-1])
    with pytest.raises(ContractValidationError, match="adjusted"):
        strategy.run(
            replace(
                market, assets={"ETF": replace(data, corporate_actions=(in_window,))}
            ),
            window,
        )
