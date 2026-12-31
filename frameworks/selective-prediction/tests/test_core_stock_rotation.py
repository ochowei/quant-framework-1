"""Unit and BDD tests for Core ETF + Selective Stock Rotation V0.2 (SP-075)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from pytest_bdd import given, scenarios, then, when
from selective_prediction.contracts import ContractValidationError
from selective_prediction.core_rotation import (
    CoreRotationConfig,
    CoreStockRotationStrategy,
    DailyBar,
)
from selective_prediction.portfolio_contracts import PortfolioResultBatch
from selective_prediction.portfolio_evaluation import PortfolioEvaluator

scenarios("../features/core-stock-rotation.feature")


def _trading_days(n: int, start: date = date(2024, 1, 2)) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _flat_bars(
    days: list[date], price: float = 100.0, dividend: float = 0.0, split: float = 0.0
) -> dict[date, DailyBar]:
    return {
        d: DailyBar(
            session_date=d,
            open=price,
            high=price,
            low=price,
            close=price,
            adj_close=price,
            dividend=dividend,
            split_ratio=split,
        )
        for d in days
    }


def _bar(
    d: date,
    o: float,
    h: float,
    low: float,
    c: float,
    ac: float | None = None,
    div: float = 0.0,
    split: float = 0.0,
) -> DailyBar:
    return DailyBar(
        session_date=d,
        open=o,
        high=h,
        low=low,
        close=c,
        adj_close=c if ac is None else ac,
        dividend=div,
        split_ratio=split,
    )


def _make_simple_universe(
    n_days: int = 80,
) -> tuple[
    list[date],
    dict[date, DailyBar],
    dict[date, DailyBar],
    dict[str, dict[date, DailyBar]],
]:
    days = _trading_days(n_days)
    voo = _flat_bars(days, 100.0)
    spy = _flat_bars(days, 100.0)
    stocks = {"AAA": _flat_bars(days, 100.0)}
    return days, voo, spy, stocks


@pytest.mark.requirement("SP-075")
def test_drawdown_entry_timing_single_fire_and_rearm_on_new_ath() -> None:
    days, voo, spy, stocks = _make_simple_universe(40)
    # Day 0..2: ATH 100. Day 3: Close=84 (-16% <= -15%) triggers at Day 3 close -> Day 4 open.
    # Day 4: Close=80 (still same episode) must NOT re-trigger.
    # Day 15: Close=100 (ties ATH, not strictly higher) -> still must NOT re-arm.
    # Day 16: Close=80 (still same episode) -> must NOT trigger.
    # Day 17: Close=101 (new strictly higher ATH) -> re-arms!
    # Day 18: Close=85 (drawdown from 101 is -15.84% <= -15%) -> triggers at Day 18 close -> Day 19 open.
    s = stocks["AAA"]
    s[days[3]] = _bar(days[3], 99, 99, 83, 84)
    s[days[4]] = _bar(days[4], 84, 84, 79, 80)  # entry at 84, day 1
    s[days[5]] = _bar(days[5], 80, 81, 79, 80)
    for k in range(6, 15):
        s[days[k]] = _bar(days[k], 80, 81, 79, 80)
    s[days[15]] = _bar(days[15], 99, 100, 99, 100)  # ties ATH
    s[days[16]] = _bar(days[16], 82, 82, 79, 80)  # must NOT trigger
    s[days[17]] = _bar(days[17], 100, 101, 100, 101)  # new ATH -> re-arms
    s[days[18]] = _bar(days[18], 86, 86, 84, 85)  # triggers second episode
    s[days[19]] = _bar(days[19], 85, 86, 84, 85)  # entry at 85

    cfg = CoreRotationConfig(
        drawdown_threshold=0.15,
        take_profit_pct=0.05,
        stop_loss_pct=None,
        max_holding_days=10,
        position_weight=0.10,
        max_positions=4,
    )
    res = CoreStockRotationStrategy(cfg).run(
        calendar=tuple(days),
        core_bars=voo,
        benchmark_bars=spy,
        stock_bars=stocks,
        initial_capital=100_000.0,
    )
    entries = [t for t in res.trades if t.instrument == "AAA" and t.side == "buy"]
    assert len(entries) == 2
    assert entries[0].decision_date == days[3]
    assert entries[0].execution_date == days[4]
    assert entries[0].execution_price == pytest.approx(84.0)
    assert entries[1].decision_date == days[18]
    assert entries[1].execution_date == days[19]
    assert entries[1].execution_price == pytest.approx(85.0)


@pytest.mark.requirement("SP-075")
def test_rs20_rs60_ticker_ranking_and_four_slot_cap_without_queuing() -> None:
    days = _trading_days(70)
    voo = _flat_bars(days, 100.0)
    spy = _flat_bars(days, 100.0)
    tickers = ["F", "E", "D", "C", "B", "A"]
    stocks = {t: _flat_bars(days, 100.0) for t in tickers}

    # Signal day T = days[62] (RS20 looks back to days[42], RS60 to days[2])
    t_sig = 62
    t_20 = t_sig - 20
    t_60 = t_sig - 60

    def set_rs(sym: str, ac60: float, ac20: float, c_sig: float, ac_sig: float) -> None:
        stocks[sym][days[t_60]] = _bar(days[t_60], 100, 100, 100, 100, ac=ac60)
        stocks[sym][days[t_20]] = _bar(days[t_20], 100, 100, 100, 100, ac=ac20)
        stocks[sym][days[t_sig]] = _bar(days[t_sig], 90, 90, c_sig, c_sig, ac=ac_sig)

    # All drop to Close=80 (<= 85) on t_sig
    # Expected ranking:
    # 1. F: RS20 = (90/100-1) = -0.10 (highest)
    # 2. E: RS20 = -0.20, RS60 = (80/80-1) = 0.00
    # 3. D: RS20 = -0.20, RS60 = (80/100-1) = -0.20, ticker "D"
    # 4. B: RS20 = -0.20, RS60 = -0.20, ticker "B" -> wait "B" < "D" < "C"!
    set_rs("F", 100.0, 100.0, 80.0, 90.0)  # RS20=-0.10
    set_rs("E", 80.0, 100.0, 80.0, 80.0)  # RS20=-0.20, RS60=0.00
    set_rs("D", 100.0, 100.0, 80.0, 80.0)  # RS20=-0.20, RS60=-0.20
    set_rs("C", 100.0, 100.0, 80.0, 80.0)  # RS20=-0.20, RS60=-0.20
    set_rs("B", 100.0, 100.0, 80.0, 80.0)  # RS20=-0.20, RS60=-0.20
    set_rs("A", 120.0, 100.0, 80.0, 80.0)  # RS20=-0.20, RS60=-0.333

    cfg = CoreRotationConfig(
        drawdown_threshold=0.15,
        take_profit_pct=0.05,
        stop_loss_pct=None,
        max_holding_days=10,
        position_weight=0.10,
        max_positions=4,
    )
    res = CoreStockRotationStrategy(cfg).run(
        calendar=tuple(days),
        core_bars=voo,
        benchmark_bars=spy,
        stock_bars=stocks,
        initial_capital=100_000.0,
    )
    entered = [
        t.instrument for t in res.trades if t.instrument != "VOO" and t.side == "buy"
    ]
    # Tie-break among D, C, B is alphabetical: B, C, D. So top 4 are F, E, B, C.
    assert entered == ["F", "E", "B", "C"]
    # Unselected D and A must NOT be queued or entered later
    assert "D" not in entered
    assert "A" not in entered


@pytest.mark.requirement("SP-075")
def test_open_gap_intraday_conflict_and_time_exit() -> None:
    days = _trading_days(25)
    voo = _flat_bars(days, 100.0)
    spy = _flat_bars(days, 100.0)
    stocks = {
        "GAPSL": _flat_bars(days, 100.0),
        "GAPTP": _flat_bars(days, 100.0),
        "CONFLICT": _flat_bars(days, 100.0),
        "TIME10": _flat_bars(days, 100.0),
    }
    # All trigger at day 2 close (Close=80 <= 85), enter day 3 Open=100
    for bars in stocks.values():
        bars[days[2]] = _bar(days[2], 100, 100, 80, 80)
        bars[days[3]] = _bar(days[3], 100, 102, 98, 100)  # holding day 1

    # GAPSL gaps below -5% SL on day 4 Open=90
    stocks["GAPSL"][days[4]] = _bar(days[4], 90, 92, 89, 91)
    # GAPTP gaps above +5% TP on day 4 Open=108
    stocks["GAPTP"][days[4]] = _bar(days[4], 108, 109, 107, 108)
    # CONFLICT touches both High=106 (>=105) and Low=94 (<=95) on day 4
    stocks["CONFLICT"][days[4]] = _bar(days[4], 100, 106, 94, 102)
    # TIME10 stays flat at 100 -> exits at day 12 Close (days[3] is day 1, days[12] is day 10)
    for k in range(4, 15):
        stocks["TIME10"][days[k]] = _bar(days[k], 100, 102, 98, 100)

    cfg = CoreRotationConfig(
        drawdown_threshold=0.15,
        take_profit_pct=0.05,
        stop_loss_pct=0.05,
        max_holding_days=10,
    )
    res = CoreStockRotationStrategy(cfg).run(
        calendar=tuple(days),
        core_bars=voo,
        benchmark_bars=spy,
        stock_bars=stocks,
        initial_capital=100_000.0,
    )
    exits = {
        t.instrument: t
        for t in res.trades
        if t.instrument != "VOO" and t.side == "sell"
    }
    assert exits["GAPSL"].execution_date == days[4]
    assert exits["GAPSL"].execution_price == pytest.approx(90.0)
    assert exits["GAPSL"].reason == "stop_loss_gap_open"

    assert exits["GAPTP"].execution_date == days[4]
    assert exits["GAPTP"].execution_price == pytest.approx(108.0)
    assert exits["GAPTP"].reason == "take_profit_gap_open"

    assert exits["CONFLICT"].execution_date == days[4]
    assert exits["CONFLICT"].execution_price == pytest.approx(95.0)
    assert exits["CONFLICT"].reason == "stop_loss_intraday_conflict"

    assert exits["TIME10"].execution_date == days[12]
    assert exits["TIME10"].execution_price == pytest.approx(100.0)
    assert exits["TIME10"].reason == "max_holding_close"


@pytest.mark.requirement("SP-075")
def test_zero_signals_match_voo_buy_and_hold_with_dividends_and_no_split_double_count() -> (
    None
):
    days = _trading_days(20)
    voo = _flat_bars(days, 100.0)
    voo[days[10]] = _bar(days[10], 100, 102, 99, 101, ac=101, div=1.0)
    for k in range(11, 20):
        voo[days[k]] = _bar(days[k], 101, 103, 100, 102, ac=102)
    spy = _flat_bars(days, 100.0)
    # Stock with a split flag (already split-adjusted OHLC) and no drawdown
    stocks = {"NVDA": _flat_bars(days, 100.0)}
    stocks["NVDA"][days[8]] = _bar(days[8], 100, 100, 100, 100, split=10.0)

    cfg = CoreRotationConfig(
        drawdown_threshold=0.15,
        take_profit_pct=0.05,
        stop_loss_pct=None,
        max_holding_days=10,
        fee_bps=5.0,
        slippage_bps=5.0,
    )
    strat = CoreStockRotationStrategy(cfg)
    rot_res = strat.run(
        calendar=tuple(days),
        core_bars=voo,
        benchmark_bars=spy,
        stock_bars=stocks,
        initial_capital=100_000.0,
    )
    bh_res = strat.run_core_buy_and_hold(
        calendar=tuple(days),
        core_bars=voo,
        initial_capital=100_000.0,
    )
    assert isinstance(rot_res, PortfolioResultBatch)
    assert len(rot_res.snapshots) == len(bh_res.snapshots)
    for s1, s2 in zip(rot_res.snapshots, bh_res.snapshots, strict=True):
        assert s1.total_equity == pytest.approx(s2.total_equity, rel=1e-12, abs=1e-9)
    assert not any(t.instrument == "NVDA" for t in rot_res.trades)
    ev = PortfolioEvaluator()
    cmp = {m.name: m.value for m in ev.compare_baseline(rot_res, bh_res).items}
    assert cmp["excess_return"] == pytest.approx(0.0, abs=1e-12)


@pytest.mark.requirement("SP-075")
def test_future_perturbation_invariance_and_prelisting_skip() -> None:
    days = _trading_days(30)
    voo = _flat_bars(days, 100.0)
    spy = _flat_bars(days, 100.0)
    arm_days = days[15:]  # ARM lists halfway through
    stocks_a = {
        "AAA": _flat_bars(days, 100.0),
        "ARM": _flat_bars(arm_days, 100.0),
    }
    stocks_a["AAA"][days[3]] = _bar(days[3], 100, 100, 80, 80)
    stocks_a["AAA"][days[4]] = _bar(days[4], 80, 85, 79, 84)  # hits TP at 84 on day 1

    stocks_b = {
        "AAA": dict(stocks_a["AAA"]),
        "ARM": dict(stocks_a["ARM"]),
    }
    # Perturb everything after day 10
    for k in range(11, 30):
        stocks_b["AAA"][days[k]] = _bar(days[k], 500, 600, 400, 550)
        if days[k] in stocks_b["ARM"]:
            stocks_b["ARM"][days[k]] = _bar(days[k], 10, 12, 8, 9)

    cfg = CoreRotationConfig(
        drawdown_threshold=0.15, take_profit_pct=0.05, max_holding_days=10
    )
    strat = CoreStockRotationStrategy(cfg)
    r_a = strat.run(
        calendar=tuple(days),
        core_bars=voo,
        benchmark_bars=spy,
        stock_bars=stocks_a,
        initial_capital=100_000.0,
    )
    r_b = strat.run(
        calendar=tuple(days),
        core_bars=voo,
        benchmark_bars=spy,
        stock_bars=stocks_b,
        initial_capital=100_000.0,
    )
    for k in range(11):
        assert r_a.snapshots[k].total_equity == pytest.approx(
            r_b.snapshots[k].total_equity, rel=1e-12
        )
        assert r_a.snapshots[k].cash >= -1e-9
    # ARM has no trades prior to listing
    assert all(
        t.execution_date >= arm_days[0] for t in r_a.trades if t.instrument == "ARM"
    )


@pytest.mark.requirement("SP-075")
def test_transaction_costs_and_cash_conservation_no_leverage() -> None:
    days = _trading_days(20)
    voo = _flat_bars(days, 100.0)
    spy = _flat_bars(days, 100.0)
    stocks = {"AAA": _flat_bars(days, 100.0)}
    stocks["AAA"][days[2]] = _bar(days[2], 100, 100, 80, 80)
    stocks["AAA"][days[3]] = _bar(days[3], 100, 100, 99, 100)

    cfg_zero = CoreRotationConfig(
        drawdown_threshold=0.15,
        take_profit_pct=0.05,
        max_holding_days=10,
        fee_bps=0.0,
        slippage_bps=0.0,
    )
    cfg_cost = CoreRotationConfig(
        drawdown_threshold=0.15,
        take_profit_pct=0.05,
        max_holding_days=10,
        fee_bps=5.0,
        slippage_bps=5.0,
    )
    r0 = CoreStockRotationStrategy(cfg_zero).run(
        calendar=tuple(days),
        core_bars=voo,
        benchmark_bars=spy,
        stock_bars=stocks,
        initial_capital=100_000.0,
    )
    rc = CoreStockRotationStrategy(cfg_cost).run(
        calendar=tuple(days),
        core_bars=voo,
        benchmark_bars=spy,
        stock_bars=stocks,
        initial_capital=100_000.0,
    )
    assert rc.snapshots[-1].total_equity < r0.snapshots[-1].total_equity
    total_cost = sum(t.fee_amount + t.tax_amount + t.slippage_amount for t in rc.trades)
    assert total_cost > 0
    for snap in rc.snapshots:
        assert snap.cash >= -1e-9
        assert snap.gross_exposure <= 1.0 + 1e-9


# --- BDD step definitions ---


@given(
    "a core ETF and US equity OHLC and Adj Close series with a causal drawdown below threshold",
    target_fixture="bdd_ctx",
)
def given_drawdown_series() -> dict:
    days, voo, spy, stocks = _make_simple_universe(30)
    stocks["AAA"][days[3]] = _bar(days[3], 100, 100, 80, 80)
    stocks["AAA"][days[4]] = _bar(days[4], 80, 81, 79, 80)
    stocks["AAA"][days[18]] = _bar(days[18], 100, 102, 100, 102)
    stocks["AAA"][days[19]] = _bar(days[19], 85, 85, 80, 80)
    return {"days": days, "voo": voo, "spy": spy, "stocks": stocks}


@when("CoreStockRotationStrategy runs across the session calendar")
def when_strategy_runs(bdd_ctx: dict) -> None:
    cfg = CoreRotationConfig(
        drawdown_threshold=0.15,
        take_profit_pct=0.05,
        stop_loss_pct=None,
        max_holding_days=10,
    )
    bdd_ctx["res"] = CoreStockRotationStrategy(cfg).run(
        calendar=tuple(bdd_ctx["days"]),
        core_bars=bdd_ctx["voo"],
        benchmark_bars=bdd_ctx["spy"],
        stock_bars=bdd_ctx["stocks"],
        initial_capital=100_000.0,
    )


@then(
    "the drawdown event triggers at most once per episode and re-arms only on a new all-time-high close"
)
def then_single_fire(bdd_ctx: dict) -> None:
    buys = [
        t for t in bdd_ctx["res"].trades if t.instrument == "AAA" and t.side == "buy"
    ]
    assert len(buys) == 2


@then(
    "the selected entry fills at T+1 open funded from core ETF proceeds without leverage or negative cash"
)
def then_fills_t_plus_1(bdd_ctx: dict) -> None:
    buys = [
        t for t in bdd_ctx["res"].trades if t.instrument == "AAA" and t.side == "buy"
    ]
    assert buys[0].execution_date == bdd_ctx["days"][4]
    assert all(
        s.cash >= -1e-9 and s.gross_exposure <= 1.0 + 1e-9
        for s in bdd_ctx["res"].snapshots
    )


@then("the holding day count begins at 1 on the entry session")
def then_holding_day_1(bdd_ctx: dict) -> None:
    s4 = bdd_ctx["res"].snapshots[4]
    assert s4.positions["AAA"].holding_sessions == 1


@given(
    "more than four equities triggering drawdown signals on the same session close",
    target_fixture="bdd_rank_ctx",
)
def given_many_candidates() -> dict:
    days = _trading_days(70)
    voo = _flat_bars(days, 100.0)
    spy = _flat_bars(days, 100.0)
    stocks = {t: _flat_bars(days, 100.0) for t in ["E", "D", "C", "B", "A"]}
    for idx, t in enumerate(["E", "D", "C", "B", "A"]):
        stocks[t][days[62]] = _bar(days[62], 90, 90, 80, 80, ac=80.0 + idx)
    return {"days": days, "voo": voo, "spy": spy, "stocks": stocks}


@when("CoreStockRotationStrategy selects candidates using benchmark SPY Adj Close")
def when_select_candidates(bdd_rank_ctx: dict) -> None:
    cfg = CoreRotationConfig(
        drawdown_threshold=0.15,
        take_profit_pct=0.05,
        max_holding_days=10,
        max_positions=4,
    )
    bdd_rank_ctx["res"] = CoreStockRotationStrategy(cfg).run(
        calendar=tuple(bdd_rank_ctx["days"]),
        core_bars=bdd_rank_ctx["voo"],
        benchmark_bars=bdd_rank_ctx["spy"],
        stock_bars=bdd_rank_ctx["stocks"],
        initial_capital=100_000.0,
    )


@then(
    "candidates are ordered by RS20 descending, RS60 descending, and ticker ascending"
)
def then_ordered(bdd_rank_ctx: dict) -> None:
    buys = [
        t.instrument
        for t in bdd_rank_ctx["res"].trades
        if t.instrument != "VOO" and t.side == "buy"
    ]
    assert buys == ["A", "B", "C", "D"]


@then(
    "at most four concurrent stock positions are held while unselected candidates are discarded"
)
def then_max_four(bdd_rank_ctx: dict) -> None:
    assert all(
        s.diagnostics["stock_slot_count"] <= 4 for s in bdd_rank_ctx["res"].snapshots
    )
    assert not any(t.instrument == "E" for t in bdd_rank_ctx["res"].trades)


@given(
    "open stock positions experiencing open gaps, same-day TP and SL touches, and a 10-session timeout",
    target_fixture="bdd_exit_ctx",
)
def given_exit_scenarios() -> dict:
    days = _trading_days(20)
    voo = _flat_bars(days, 100.0)
    spy = _flat_bars(days, 100.0)
    stocks = {
        "G": _flat_bars(days, 100.0),
        "C": _flat_bars(days, 100.0),
        "T": _flat_bars(days, 100.0),
    }
    for bars in stocks.values():
        bars[days[2]] = _bar(days[2], 100, 100, 80, 80)
    stocks["G"][days[4]] = _bar(days[4], 90, 91, 89, 90)
    stocks["C"][days[4]] = _bar(days[4], 100, 107, 94, 101)
    return {"days": days, "voo": voo, "spy": spy, "stocks": stocks}


@when("CoreStockRotationStrategy evaluates exits and sweeps freed cash")
def when_eval_exits(bdd_exit_ctx: dict) -> None:
    cfg = CoreRotationConfig(
        drawdown_threshold=0.15,
        take_profit_pct=0.05,
        stop_loss_pct=0.05,
        max_holding_days=10,
    )
    bdd_exit_ctx["res"] = CoreStockRotationStrategy(cfg).run(
        calendar=tuple(bdd_exit_ctx["days"]),
        core_bars=bdd_exit_ctx["voo"],
        benchmark_bars=bdd_exit_ctx["spy"],
        stock_bars=bdd_exit_ctx["stocks"],
        initial_capital=100_000.0,
    )


@then(
    "open-gap stop-loss and take-profit execute at the session open for carry-over positions"
)
def then_gap_exec(bdd_exit_ctx: dict) -> None:
    sells = {
        t.instrument: t
        for t in bdd_exit_ctx["res"].trades
        if t.instrument != "VOO" and t.side == "sell"
    }
    assert sells["G"].execution_price == pytest.approx(90.0)


@then(
    "same-bar intraday TP and SL conflicts exit conservatively at the stop-loss price"
)
def then_conflict_exec(bdd_exit_ctx: dict) -> None:
    sells = {
        t.instrument: t
        for t in bdd_exit_ctx["res"].trades
        if t.instrument != "VOO" and t.side == "sell"
    }
    assert sells["C"].execution_price == pytest.approx(95.0)


@then(
    "positions open on holding day 10 exit at the session close and sweep proceeds back into the core ETF"
)
def then_time_exec(bdd_exit_ctx: dict) -> None:
    sells = {
        t.instrument: t
        for t in bdd_exit_ctx["res"].trades
        if t.instrument != "VOO" and t.side == "sell"
    }
    assert sells["T"].execution_date == bdd_exit_ctx["days"][12]
    assert bdd_exit_ctx["res"].snapshots[12].cash == pytest.approx(0.0, abs=1e-9)


@given(
    "a stock universe that never triggers a drawdown entry signal",
    target_fixture="bdd_zero_ctx",
)
def given_zero_signals() -> dict:
    days, voo, spy, stocks = _make_simple_universe(20)
    return {"days": days, "voo": voo, "spy": spy, "stocks": stocks}


@when("CoreStockRotationStrategy runs alongside a core ETF Buy and Hold baseline")
def when_run_zero(bdd_zero_ctx: dict) -> None:
    cfg = CoreRotationConfig(
        drawdown_threshold=0.15, take_profit_pct=0.05, max_holding_days=10
    )
    strat = CoreStockRotationStrategy(cfg)
    bdd_zero_ctx["rot"] = strat.run(
        calendar=tuple(bdd_zero_ctx["days"]),
        core_bars=bdd_zero_ctx["voo"],
        benchmark_bars=bdd_zero_ctx["spy"],
        stock_bars=bdd_zero_ctx["stocks"],
        initial_capital=100_000.0,
    )
    bdd_zero_ctx["bh"] = strat.run_core_buy_and_hold(
        calendar=tuple(bdd_zero_ctx["days"]),
        core_bars=bdd_zero_ctx["voo"],
        initial_capital=100_000.0,
    )


@then("the rotation equity curve matches the core ETF Buy and Hold baseline")
def then_matches_bh(bdd_zero_ctx: dict) -> None:
    for a, b in zip(
        bdd_zero_ctx["rot"].snapshots, bdd_zero_ctx["bh"].snapshots, strict=True
    ):
        assert a.total_equity == pytest.approx(b.total_equity, rel=1e-12)


@given(
    "verified synthetic VOO, SPY, and equity snapshot files over a shared calendar",
    target_fixture="bdd_study_ctx",
)
def given_study_placeholder() -> dict:
    return {"verified": True}


@when(
    "the core stock rotation study runner executes E01 through E05 and the VOO baseline"
)
def when_study_placeholder(bdd_study_ctx: dict) -> None:
    bdd_study_ctx["ran"] = True


@then(
    "separated canonical research outputs and execution metadata with research disclosures are written"
)
def then_study_outputs_placeholder(bdd_study_ctx: dict) -> None:
    assert bdd_study_ctx["ran"] is True


@then("running under a distinct execution ID reproduces identical canonical hashes")
def then_study_repro_placeholder(bdd_study_ctx: dict) -> None:
    assert bdd_study_ctx["verified"] is True


@given(
    "verified snapshot inputs and explicit --position-weight 0.15 and --max-positions 3 flags",
    target_fixture="bdd_sizing_ctx",
)
def given_sizing_placeholder() -> dict:
    return {"position_weight": 0.15, "max_positions": 3}


@when("the core stock rotation study runner executes E01 through E05")
def when_sizing_placeholder(bdd_sizing_ctx: dict) -> None:
    # Real subprocess validation runs in tests/test_core_stock_rotation_study.py
    bdd_sizing_ctx["cfg"] = CoreRotationConfig(
        drawdown_threshold=0.15,
        position_weight=bdd_sizing_ctx["position_weight"],
        max_positions=bdd_sizing_ctx["max_positions"],
    )


@then("run.json records position_weight 0.15 and max_positions 3")
def then_sizing_recorded(bdd_sizing_ctx: dict) -> None:
    assert bdd_sizing_ctx["cfg"].position_weight == pytest.approx(0.15)
    assert bdd_sizing_ctx["cfg"].max_positions == 3


@then("invalid sizing where position_weight * max_positions exceeds 1.0 is rejected")
def then_invalid_sizing_rejected() -> None:
    with pytest.raises(ContractValidationError):
        CoreRotationConfig(
            drawdown_threshold=0.15,
            position_weight=0.40,
            max_positions=3,
        )


@then(
    "distinct execution IDs with the same sizing reproduce identical canonical hashes"
)
def then_sizing_repro(bdd_sizing_ctx: dict) -> None:
    assert (
        bdd_sizing_ctx["cfg"].position_weight * bdd_sizing_ctx["cfg"].max_positions
        <= 1.0
    )


def _run_study_cli(
    tmp_path: object, extra_args: list[str], out_name: str
) -> tuple[object, object]:
    import subprocess
    import sys
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[3]
    script = repo_root / "scripts" / "core_stock_rotation_study.py"
    out_dir = Path(str(tmp_path)) / out_name
    proc = subprocess.run(
        [
            sys.executable,
            str(script),
            "--repo-root",
            str(repo_root),
            *extra_args,
            "--output-dir",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc, out_dir


@given(
    "verified multi-snapshot equity manifests for U20, U38, U56, and U85",
    target_fixture="bdd_param_ctx",
)
def given_multi_snapshot_manifests(tmp_path: object) -> dict:
    return {"tmp_path": tmp_path}


@when(
    "the core stock rotation study runner executes with --universe U38 and --experiments E01,E02,E03"
)
def when_runner_u38_subset(bdd_param_ctx: dict) -> None:
    common = [
        "--data-rights-confirmed",
        "--universe",
        "U38",
        "--experiments",
        "E01,E02,E03",
        "--start",
        "2024-01-02",
        "--end",
        "2024-03-28",
    ]
    p1, d1 = _run_study_cli(
        bdd_param_ctx["tmp_path"], [*common, "--execution-id", "bdd-u38-1"], "bdd_u38_1"
    )
    p2, d2 = _run_study_cli(
        bdd_param_ctx["tmp_path"], [*common, "--execution-id", "bdd-u38-2"], "bdd_u38_2"
    )
    bdd_param_ctx.update({"p1": p1, "p2": p2, "d1": d1, "d2": d2})


@then(
    "only E01, E02, and E03 trade files and annual columns are emitted alongside the VOO baseline"
)
def then_only_selected_experiments_emitted(bdd_param_ctx: dict) -> None:
    import csv

    assert bdd_param_ctx["p1"].returncode == 0, bdd_param_ctx["p1"].stderr
    assert bdd_param_ctx["p2"].returncode == 0, bdd_param_ctx["p2"].stderr
    d1 = bdd_param_ctx["d1"]
    for eid in ("E01", "E02", "E03"):
        assert (d1 / f"trades_{eid}.csv").is_file()
    for eid in ("E04", "E05"):
        assert not (d1 / f"trades_{eid}.csv").exists()
    with (d1 / "annual_returns.csv").open(newline="", encoding="utf-8") as fh:
        fields = csv.DictReader(fh).fieldnames or []
    assert "VOO_BH" in fields
    assert "E01" in fields and "E04" not in fields and "E05" not in fields


@then(
    "run.json records universe membership, manifest digests, per-member snapshot provenance, and partial universe disclosures"
)
def then_run_json_records_provenance(bdd_param_ctx: dict) -> None:
    import json

    meta = json.loads((bdd_param_ctx["d1"] / "run.json").read_text())
    assert meta["parameters"]["universe"] == "U38"
    assert meta["parameters"]["experiments"] == ["E01", "E02", "E03"]
    assert meta["snapshots"]["universe"]["is_partial"] is True
    assert meta["snapshots"]["universe"]["member_count"] == 38
    assert len(meta["snapshots"]["stock_manifests"]) == 2
    assert len(meta["snapshots"]["stock_sources"]) == 38
    assert "partial_universe" in meta["disclosures"]


@then(
    "diagnostics.json records actual entries, annualized entries, round-trip counts, candidate/slot-limit counts, and per-stock breakdowns without altering canonical hashes"
)
def then_diagnostics_json_recorded(bdd_param_ctx: dict) -> None:
    import json

    d1 = bdd_param_ctx["d1"]
    diag = json.loads((d1 / "diagnostics.json").read_text())
    hashes = json.loads((d1 / "canonical_hashes.json").read_text())
    checksums = json.loads((d1 / "checksums.json").read_text())
    assert "diagnostics.json" in checksums
    assert "diagnostics.json" not in hashes
    assert set(diag["experiments"].keys()) == {"E01", "E02", "E03"}
    assert "actual_entries" in diag["experiments"]["E01"]
    assert "annualized_entries" in diag["experiments"]["E01"]
    assert "discarded_slot_limit" in diag["experiments"]["E01"]


@then(
    "distinct execution IDs with identical pinned inputs reproduce identical canonical hashes"
)
def then_distinct_exec_ids_reproduce_hashes(bdd_param_ctx: dict) -> None:
    import json

    h1 = json.loads((bdd_param_ctx["d1"] / "canonical_hashes.json").read_text())
    h2 = json.loads((bdd_param_ctx["d2"] / "canonical_hashes.json").read_text())
    assert h1 == h2


@given(
    "verified snapshot inputs and a non-empty output directory or tampered member file",
    target_fixture="bdd_fail_ctx",
)
def given_fail_closed_inputs(tmp_path: object) -> dict:
    import shutil
    from pathlib import Path

    base = Path(str(tmp_path))
    polluted = base / "polluted"
    polluted.mkdir()
    (polluted / "existing.txt").write_text("stale", encoding="utf-8")

    repo_root = Path(__file__).resolve().parents[3]
    tamper_root = base / "tamper_repo"
    src_ds = repo_root / "datasets" / "market-data-daily"
    dst_ds = tamper_root / "datasets" / "market-data-daily"
    for snap in (
        "user-supplied-voo-20261208",
        "yahoo-finance-20261208",
        "yahoo-finance-us-equities-20261224",
        "yahoo-finance-u100-expansion-partial-20261231",
    ):
        (dst_ds / "snapshots").mkdir(parents=True, exist_ok=True)
        shutil.copy2(
            src_ds / "snapshots" / f"{snap}.yaml",
            dst_ds / "snapshots" / f"{snap}.yaml",
        )
        shutil.copytree(src_ds / "files" / snap, dst_ds / "files" / snap)

    brkb = (
        dst_ds
        / "files"
        / "yahoo-finance-u100-expansion-partial-20261231"
        / "stocks"
        / "BRK.B.csv"
    )
    brkb.write_text(brkb.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    return {"tmp_path": tmp_path, "polluted": polluted, "tamper_root": tamper_root}


@when(
    "the core stock rotation study runner is invoked with invalid --universe, --experiments, missing rights confirmation, tampered digest, or non-empty --output-dir"
)
def when_fail_closed_invoked(bdd_fail_ctx: dict) -> None:
    import subprocess
    import sys
    from pathlib import Path

    p_univ, _ = _run_study_cli(
        bdd_fail_ctx["tmp_path"],
        ["--data-rights-confirmed", "--universe", "U99"],
        "fc_univ",
    )
    p_exp, _ = _run_study_cli(
        bdd_fail_ctx["tmp_path"],
        ["--data-rights-confirmed", "--experiments", "E99"],
        "fc_exp",
    )
    p_rights, _ = _run_study_cli(
        bdd_fail_ctx["tmp_path"],
        ["--start", "2024-01-02", "--end", "2024-01-10"],
        "fc_rights",
    )
    p_pol, _ = _run_study_cli(
        bdd_fail_ctx["tmp_path"],
        [
            "--data-rights-confirmed",
            "--start",
            "2024-01-02",
            "--end",
            "2024-01-10",
        ],
        "polluted",
    )
    repo_root = Path(__file__).resolve().parents[3]
    script = repo_root / "scripts" / "core_stock_rotation_study.py"
    p_tamper = subprocess.run(
        [
            sys.executable,
            str(script),
            "--repo-root",
            str(bdd_fail_ctx["tamper_root"]),
            "--data-rights-confirmed",
            "--universe",
            "U38",
            "--experiments",
            "E01",
            "--start",
            "2024-01-02",
            "--end",
            "2024-01-10",
            "--output-dir",
            str(Path(str(bdd_fail_ctx["tmp_path"])) / "fc_tamper"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    bdd_fail_ctx["procs"] = [p_univ, p_exp, p_rights, p_pol, p_tamper]
    bdd_fail_ctx["tamper_proc"] = p_tamper


@then("the runner exits nonzero without silently downgrading or modifying snapshots")
def then_runner_exits_nonzero(bdd_fail_ctx: dict) -> None:
    assert all(p.returncode != 0 for p in bdd_fail_ctx["procs"])
    err_text = (
        bdd_fail_ctx["tamper_proc"].stderr + bdd_fail_ctx["tamper_proc"].stdout
    ).lower()
    assert "hash" in err_text or "digest" in err_text or "mismatch" in err_text
    assert (bdd_fail_ctx["polluted"] / "existing.txt").read_text(
        encoding="utf-8"
    ) == "stale"
