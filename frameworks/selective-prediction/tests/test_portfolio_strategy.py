"""Acceptance and accounting tests for SP-050 and SP-051."""

from __future__ import annotations

import importlib
import importlib.util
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

FEATURE = "../features/portfolio-strategy.feature"


def _portfolio_strategy():
    spec = importlib.util.find_spec("selective_prediction.portfolio_strategy")
    assert spec is not None, "multi-asset portfolio strategy is not implemented"
    return importlib.import_module("selective_prediction.portfolio_strategy")


def _md(
    instrument: str,
    rows: tuple[tuple[date, float], ...],
    *,
    price_field: str = "Close",
    adjustment: str = "unadjusted_close",
) -> MarketData:
    return MarketData(
        instrument=instrument,
        observations=tuple(MarketObservation(session_date=d, price=p) for d, p in rows),
        source_id="synthetic",
        dataset_id="market-data-daily",
        snapshot_id="syn-snap",
        member=f"assets/{instrument}.csv",
        input_sha256="a" * 64,
        price_field=price_field,
        frequency="daily",
        price_unit="USD",
        adjustment_semantics=adjustment,
    )


def _dir_batch(
    instrument: str,
    rows: tuple[tuple[date, int | None, SelectionStatus, float | None], ...],
    *,
    method_id: str = "dir_method",
    variant_id: str = "v1",
) -> PredictionBatch:
    preds, sels = [], []
    for idx, (day, val, status, score) in enumerate(rows):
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
                reliability=(
                    ReliabilityEstimate("score", score, "model_score")
                    if score is not None
                    else None
                ),
            )
        )
        sels.append(Selection(pid, status, f"status_{status.value}"))
    return PredictionBatch(tuple(preds), tuple(sels))


@scenario(
    FEATURE,
    "Multi-asset Buy and Hold maintains 60/40 weights without periodic rebalancing",
)
@pytest.mark.requirement("SP-050", "SP-051")
def test_multi_asset_buy_and_hold_60_40():
    pass


@given(
    "two assets starting with 1000 initial capital and 60/40 initial weights with zero fees",
    target_fixture="bh_setup",
)
def bh_setup():
    d1, d2 = date(2025, 1, 2), date(2025, 1, 3)
    pmd = PortfolioMarketData(
        portfolio_id="bh-port",
        assets={
            "AAA": _md("AAA", ((d1, 100.0), (d2, 110.0))),
            "BBB": _md("BBB", ((d1, 100.0), (d2, 90.0))),
        },
        calendar=(d1, d2),
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=d1,
        end=d2,
        training_cutoffs={"AAA": date(2025, 1, 1), "BBB": date(2025, 1, 1)},
    )
    return pmd, window


@when(
    "asset A rises 10 percent and asset B falls 10 percent under Multi-Asset Buy and Hold",
    target_fixture="bh_result",
)
def run_bh(bh_setup):
    api = _portfolio_strategy()
    pmd, window = bh_setup
    strat = api.MultiAssetBuyAndHoldStrategy(
        initial_capital=1000.0,
        weights={"AAA": 0.6, "BBB": 0.4},
        fee_bps=0.0,
        slippage_bps=0.0,
    )
    return strat.run(pmd, window)


@then("terminal portfolio equity equals 1020 with no rebalancing trades")
def verify_bh(bh_result):
    assert len(bh_result.trades) == 2
    assert all(t.execution_date == date(2025, 1, 2) for t in bh_result.trades)
    assert bh_result.snapshots[0].total_equity == pytest.approx(1000.0)
    assert bh_result.snapshots[-1].total_equity == pytest.approx(1020.0)
    # Weights drift naturally without rebalancing: 660/1020 and 360/1020
    assert bh_result.snapshots[-1].positions["AAA"].actual_weight == pytest.approx(
        660.0 / 1020.0
    )
    assert bh_result.snapshots[-1].positions["BBB"].actual_weight == pytest.approx(
        360.0 / 1020.0
    )


@scenario(
    FEATURE,
    "Signal-driven long-short strategy enforces exposure competition, next-session fill, take-profit gap and reversal exit",
)
@pytest.mark.requirement("SP-050", "SP-051")
def test_signal_driven_long_short_lifecycle():
    pass


@given(
    "two verified assets with simultaneous long and short signals, a take-profit gap, and an opposite signal",
    target_fixture="ls_setup",
)
def ls_setup():
    # Sessions: d0..d4
    # d0 close: AAA=+1 (accepted), BBB=-1 (accepted); each wants 0.6 -> sum 1.2 > 1.0 -> scaled to 0.5 / -0.5
    # d1 fill: AAA bought @ 100 (500 notional, 5 shares), BBB shorted @ 100 (500 notional, -5 shares, 500 collateral)
    # d1 close: AAA=110 (+10% >= 5% TP confirmed at d1 close!) -> scheduled to exit at d2
    #           BBB=98 (open short); signal on d1 for BBB is +1 (opposite!) -> scheduled to exit at d2 (no immediate flip!)
    # d2 fill: AAA gaps to 115 -> fills at actual 115 (not 105!), PnL = 5*(115-100)=+75
    #          BBB fills cover @ 96 -> PnL = 5*(100-96)=+20, stays flat (not long!)
    # d3: both flat, no new signals
    d0, d1, d2, d3 = (
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 6),
        date(2025, 1, 7),
    )
    close_a = _md("AAA", ((d0, 100.0), (d1, 110.0), (d2, 115.0), (d3, 120.0)))
    close_b = _md("BBB", ((d0, 100.0), (d1, 98.0), (d2, 96.0), (d3, 95.0)))
    # Separate execution prices (e.g. next-day Open)
    exec_a = _md(
        "AAA",
        ((d0, 99.0), (d1, 100.0), (d2, 115.0), (d3, 118.0)),
        price_field="Open",
    )
    exec_b = _md(
        "BBB",
        ((d0, 101.0), (d1, 100.0), (d2, 96.0), (d3, 95.0)),
        price_field="Open",
    )
    pmd = PortfolioMarketData(
        portfolio_id="ls-demo",
        assets={"AAA": close_a, "BBB": close_b},
        execution_prices={"AAA": exec_a, "BBB": exec_b},
        calendar=(d0, d1, d2, d3),
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=d0,
        end=d3,
        training_cutoffs={"AAA": date(2025, 1, 1), "BBB": date(2025, 1, 1)},
    )
    preds = {
        "AAA": _dir_batch(
            "AAA",
            (
                (d0, 1, SelectionStatus.ACCEPTED, 0.9),
                (d1, 1, SelectionStatus.ACCEPTED, 0.9),
            ),
        ),
        "BBB": _dir_batch(
            "BBB",
            (
                (d0, -1, SelectionStatus.ACCEPTED, 0.9),
                (
                    d1,
                    1,
                    SelectionStatus.ACCEPTED,
                    0.9,
                ),  # opposite signal -> exit without flip
            ),
        ),
    }
    return pmd, window, preds


@when(
    "the signal-driven multi-asset portfolio strategy executes under a 100 percent gross exposure cap",
    target_fixture="ls_result",
)
def run_ls(ls_setup):
    api = _portfolio_strategy()
    pmd, window, preds = ls_setup
    policy = api.AllocationPolicyConfig(
        target_weight_per_signal=0.6,
        max_gross_exposure=1.0,
        max_single_weight=0.6,
        allow_short=True,
        competition_rule="proportional",
        flip_on_reversal=False,
    )
    exec_cfg = api.ExecutionConfig(
        take_profit_pct=0.05,
        max_holding_periods=7,
        holding_unit="trading_sessions",
        fee_bps=0.0,
        slippage_bps=0.0,
        execution_price_semantics="next_session_open",
    )
    strat = api.MultiAssetPortfolioStrategy(
        strategy_id="ls_dynamic",
        initial_capital=1000.0,
        allocation_policy=policy,
        execution_config=exec_cfg,
    )
    return strat.run(pmd, window, predictions=preds)


@then(
    "entries fill at the next tradable session within exposure and short-collateral limits"
)
def verify_ls_entries(ls_result):
    d0, d1 = date(2025, 1, 2), date(2025, 1, 3)
    # No fill on d0 (signal confirmed at d0 close -> executed at d1 open)
    assert ls_result.snapshots[0].gross_exposure == 0.0
    entries = [t for t in ls_result.trades if t.execution_date == d1]
    assert len(entries) == 2
    by_inst = {t.instrument: t for t in entries}
    assert by_inst["AAA"].side == "buy"
    assert by_inst["AAA"].decision_date == d0
    assert by_inst["AAA"].notional == pytest.approx(500.0)
    assert by_inst["BBB"].side == "short"
    assert by_inst["BBB"].decision_date == d0
    assert by_inst["BBB"].notional == pytest.approx(500.0)
    assert ls_result.snapshots[1].collateral_reserved == pytest.approx(500.0)
    assert ls_result.snapshots[1].gross_exposure <= 1.0 + 1e-6


@then(
    "close-confirmed take-profit settles at the next session gap price while opposite signals exit without immediate flip"
)
def verify_ls_exits(ls_result):
    d2 = date(2025, 1, 6)
    exits = [t for t in ls_result.trades if t.execution_date == d2]
    assert len(exits) == 2
    by_inst = {t.instrument: t for t in exits}
    assert by_inst["AAA"].side == "sell"
    assert by_inst["AAA"].execution_price == pytest.approx(115.0)
    assert by_inst["AAA"].reason == "take_profit_exit"
    assert by_inst["BBB"].side == "cover"
    assert by_inst["BBB"].execution_price == pytest.approx(96.0)
    assert by_inst["BBB"].reason == "reversal_exit"
    # Final equity = 1000 + 5*(115-100) + 5*(100-96) = 1000 + 75 + 20 = 1095
    assert ls_result.snapshots[2].positions["BBB"].quantity == 0.0  # no immediate flip!
    assert ls_result.snapshots[2].total_equity == pytest.approx(1095.0)
    assert ls_result.snapshots[-1].total_equity == pytest.approx(1095.0)
    assert (
        ls_result.assumptions["short_borrow_and_dividend_compensation"]
        == "not_modeled_simulation"
    )


@pytest.mark.requirement("SP-050")
def test_allocation_policy_thresholds_priority_zero_trade_and_neutrality():
    api = _portfolio_strategy()
    d0, d1, d2 = date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6)
    pmd = PortfolioMarketData(
        portfolio_id="prio-port",
        assets={
            "AAA": _md("AAA", ((d0, 100.0), (d1, 100.0), (d2, 105.0))),
            "BBB": _md("BBB", ((d0, 100.0), (d1, 100.0), (d2, 95.0))),
        },
        calendar=(d0, d1, d2),
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
    )
    win = CommonEvaluationWindow(
        start=d0,
        end=d2,
        training_cutoffs={"AAA": date(2025, 1, 1), "BBB": date(2025, 1, 1)},
    )

    # Equal-weight Buy and Hold default (50/50)
    bh_eq = api.MultiAssetBuyAndHoldStrategy(initial_capital=1000.0).run(pmd, win)
    assert bh_eq.snapshots[-1].total_equity == pytest.approx(1000.0)

    # Zero-trade when all signals rejected/abstained/below per-instrument threshold
    rejected_preds = {
        "AAA": _dir_batch("AAA", ((d0, 1, SelectionStatus.REJECTED, 0.9),)),
        "BBB": _dir_batch("BBB", ((d0, 1, SelectionStatus.ACCEPTED, 0.4),)),
    }
    strat_zero = api.MultiAssetPortfolioStrategy(
        strategy_id="zero_trade",
        initial_capital=1000.0,
        allocation_policy=api.AllocationPolicyConfig(
            target_weight_per_signal=0.6,
            per_instrument_thresholds={"AAA": 0.5, "BBB": 0.8},
            allow_short=True,
        ),
    )
    res_zero = strat_zero.run(pmd, win, predictions=rejected_preds)
    assert len(res_zero.trades) == 0
    assert all(s.total_equity == pytest.approx(1000.0) for s in res_zero.snapshots)
    assert all(s.gross_exposure == 0.0 for s in res_zero.snapshots)

    # Deterministic priority competition: AAA gets 0.6, BBB gets remaining 0.4
    both_preds = {
        "AAA": _dir_batch("AAA", ((d0, 1, SelectionStatus.ACCEPTED, 0.9),)),
        "BBB": _dir_batch("BBB", ((d0, 1, SelectionStatus.ACCEPTED, 0.9),)),
    }
    strat_prio = api.MultiAssetPortfolioStrategy(
        strategy_id="prio_test",
        initial_capital=1000.0,
        allocation_policy=api.AllocationPolicyConfig(
            target_weight_per_signal=0.6,
            max_gross_exposure=1.0,
            max_single_weight=0.6,
            competition_rule="instrument_priority",
            instrument_priority=("AAA", "BBB"),
        ),
    )
    res_prio = strat_prio.run(pmd, win, predictions=both_preds)
    by_inst = {t.instrument: t for t in res_prio.trades}
    assert by_inst["AAA"].notional == pytest.approx(600.0)
    assert by_inst["BBB"].notional == pytest.approx(400.0)


@pytest.mark.requirement("SP-051")
def test_holding_units_fees_slippage_holiday_deferral_and_causality():
    api = _portfolio_strategy()
    # Calendar includes weekend gap: Thu Jan 2, Fri Jan 3, Mon Jan 6, Tue Jan 7, Wed Jan 8
    d0, d1, d2, d3, d4 = (
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 6),
        date(2025, 1, 7),
        date(2025, 1, 8),
    )
    # AAA is missing on d1 (holiday), so signal at d0 close defers entry fill to d2!
    asset_a = _md("AAA", ((d0, 100.0), (d2, 100.0), (d3, 100.0), (d4, 100.0)))
    asset_b = _md(
        "BBB", ((d0, 100.0), (d1, 100.0), (d2, 100.0), (d3, 100.0), (d4, 100.0))
    )
    pmd = PortfolioMarketData(
        portfolio_id="hold-port",
        assets={"AAA": asset_a, "BBB": asset_b},
        calendar=(d0, d1, d2, d3, d4),
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
    )
    win = CommonEvaluationWindow(
        start=d0,
        end=d4,
        training_cutoffs={"AAA": date(2025, 1, 1), "BBB": date(2025, 1, 1)},
    )
    preds = {
        "AAA": _dir_batch("AAA", ((d0, 1, SelectionStatus.ACCEPTED, 0.9),)),
        "BBB": _dir_batch("BBB", ((d0, 1, SelectionStatus.ACCEPTED, 0.9),)),
    }

    # Test 1: calendar_days holding limit = 3 days on BBB (entered d1=Jan 3 -> Jan 6 is 3 calendar days -> exit confirmed d2 close, filled d3)
    strat_cal = api.MultiAssetPortfolioStrategy(
        strategy_id="hold_cal",
        initial_capital=1000.0,
        allocation_policy=api.AllocationPolicyConfig(target_weight_per_signal=0.5),
        execution_config=api.ExecutionConfig(
            max_holding_periods=3,
            holding_unit="calendar_days",
            fee_bps=10.0,
            slippage_bps=5.0,
        ),
    )
    res_cal = strat_cal.run(pmd, win, predictions=preds)
    a_entries = [t for t in res_cal.trades if t.instrument == "AAA" and t.side == "buy"]
    assert a_entries[0].execution_date == d2  # deferred past missing d1!
    b_exits = [t for t in res_cal.trades if t.instrument == "BBB" and t.side == "sell"]
    assert len(b_exits) == 1
    assert b_exits[0].reason == "max_holding_exit"
    assert b_exits[0].execution_date == d3
    # Verify exact fee + slippage accounting on constant 100 prices
    total_cost = sum(t.fee_amount + t.slippage_amount for t in res_cal.trades)
    assert total_cost > 0
    assert res_cal.snapshots[-1].total_equity == pytest.approx(1000.0 - total_cost)

    # Test 2: trading_sessions holding limit = 1 session on BBB (entered d1 -> 1 session at d1 close -> exit d2)
    strat_sess = api.MultiAssetPortfolioStrategy(
        strategy_id="hold_sess",
        initial_capital=1000.0,
        allocation_policy=api.AllocationPolicyConfig(target_weight_per_signal=0.5),
        execution_config=api.ExecutionConfig(
            max_holding_periods=1,
            holding_unit="trading_sessions",
            fee_bps=0.0,
            slippage_bps=0.0,
        ),
    )
    res_sess = strat_sess.run(pmd, win, predictions=preds)
    b_sess_exits = [
        t for t in res_sess.trades if t.instrument == "BBB" and t.side == "sell"
    ]
    assert b_sess_exits[0].execution_date == d2

    # Test 3: Future price perturbation at d4 must NOT affect decisions/snapshots on d0..d3
    asset_b_alt = _md(
        "BBB", ((d0, 100.0), (d1, 100.0), (d2, 100.0), (d3, 100.0), (d4, 500.0))
    )
    pmd_alt = PortfolioMarketData(
        portfolio_id="hold-port",
        assets={"AAA": asset_a, "BBB": asset_b_alt},
        calendar=(d0, d1, d2, d3, d4),
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
    )
    res_alt = strat_sess.run(pmd_alt, win, predictions=preds)
    assert res_sess.decisions[:4] == res_alt.decisions[:4]
    assert res_sess.snapshots[:4] == res_alt.snapshots[:4]

    # Reject invalid Buy and Hold weights > max_gross_exposure
    with pytest.raises(ContractValidationError, match="weight"):
        api.MultiAssetBuyAndHoldStrategy(
            initial_capital=1000.0, weights={"AAA": 0.7, "BBB": 0.5}
        )
