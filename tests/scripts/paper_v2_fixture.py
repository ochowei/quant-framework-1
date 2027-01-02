"""Network-free V2 execution and hand-audited micro-fixtures."""

import csv
import sys
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

from selective_prediction.core_rotation import DailyBar

from scripts.core_rotation_paper_simulation import (
    _run_v2,
    member_mapping,
    simulate,
    windows,
)


def bar(day, op, close=None, *, high=None, low=None, dividend=0.0, split=0.0):
    close = op if close is None else close
    return DailyBar(
        day,
        op,
        high if high is not None else max(op, close),
        low if low is not None else min(op, close),
        close,
        close * 0.5,
        dividend,
        split,
    )


def micro():
    # A strict new relative high re-arms, however a crossing during cooldown
    # consumes that epoch. Price recovery and selling are not re-arms.
    days = tuple(date(2026, 1, 1) + timedelta(days=i) for i in range(16))
    prices = [100, 84, 90, 101, 84, 90, 90, 90, 90, 90, 90, 84, 102, 85, 85, 85]
    market = {
        "VOO": {d: bar(d, 100, dividend=2, split=2) for d in days},
        "AAPL": {
            d: bar(d, p, dividend=5, split=2) for d, p in zip(days, prices, strict=True)
        },
    }
    r = _run_v2(market, days, "S2-V2", 0.20)
    buys = [t for t in r.trades if t.side == "buy" and t.instrument == "AAPL"]
    assert [t.decision_date for t in buys] == [days[1], days[13]]
    # Scaling adjusted close, adding dividends or splits must not change any fill.
    changed = {
        s: {
            d: replace(b, adj_close=b.close * 10, dividend=0, split_ratio=0)
            for d, b in rs.items()
        }
        for s, rs in market.items()
    }
    other = _run_v2(changed, days, "S2-V2", 0.20)
    assert r.trades == other.trades and r.snapshots == other.snapshots
    # A future observation cannot change any past fill, decision, or snapshot.
    prefix = _run_v2(market, days[:8], "S2-V2", 0.20)
    assert prefix.snapshots == r.snapshots[:8]
    assert prefix.decisions == r.decisions[:8]
    assert prefix.trades == tuple(t for t in r.trades if t.execution_date <= days[7])


def main(output):
    micro()
    as_of = datetime.fromisoformat("2026-12-07T22:00:00+00:00")
    start, report, sessions = windows(as_of)
    k = next(i for i, d in enumerate(sessions) if d >= report) - 2
    bars = {}
    for symbol in member_mapping():
        series = {}
        for i, d in enumerate(sessions):
            voo = 100.0 if i < k else 120.0
            op = close = voo
            high = low = None
            if symbol == "VOO" and i == k + 3:
                op, close = 125.0, 120.0
            if i >= k and symbol in ("AAPL", "AMZN", "MSFT", "GOOGL"):
                op = close = {"AAPL": 80.0, "AMZN": 90.0, "MSFT": 90.0, "GOOGL": 100.0}[
                    symbol
                ]
                if i == k + 1 and symbol == "AAPL":
                    high = 100.0  # Intraday TP must not trigger.
                if i == k + 2 and symbol == "AAPL":
                    close = 85.0  # TP decided here...
                if i == k + 3 and symbol == "AAPL":
                    op = 81.0  # ...exits next Open, not threshold or Close.
                    close = 85.0
                if i >= k + 2 and symbol == "MSFT":
                    close = 81.0
                    if i > k + 2:
                        op = 80.0
            if symbol == "NVDA" and i >= len(sessions) - 2:
                op = close = 95.0
            series[d] = bar(
                d,
                op,
                close,
                high=high,
                low=low,
                dividend=1.0,
                split=2.0 if i == k + 1 else 0.0,
            )
        bars[symbol] = series
    result = _run_v2(bars, sessions, "S2-V2", 0.20)
    trades = [t for t in result.trades if t.instrument != "VOO"]
    buys = [t for t in trades if t.side == "buy"]
    assert [t.instrument for t in buys[:3]] == ["AAPL", "AMZN", "MSFT"]
    assert all(
        t.decision_date == sessions[k] and t.execution_date == sessions[k + 1]
        for t in buys[:3]
    )
    assert len({round(t.notional, 6) for t in buys[:3]}) == 1
    sells = {t.instrument: t for t in trades if t.side == "sell"}
    assert (
        sells["AAPL"].decision_date == sessions[k + 2]
        and sells["AAPL"].execution_date == sessions[k + 3]
        and sells["AAPL"].execution_price == 81.0
    )
    assert (
        sells["MSFT"].decision_date == sessions[k + 2]
        and sells["MSFT"].execution_date == sessions[k + 3]
        and sells["MSFT"].execution_price == 80.0
    )
    assert (
        sells["AMZN"].decision_date == sessions[k + 20]
        and sells["AMZN"].execution_date == sessions[k + 21]
    )
    assert "NVDA" in result.snapshots[-1].positions
    assert all(
        s.dividend_income == 0
        and s.cash >= -1e-7
        and sum(p.instrument != "VOO" for p in s.positions.values()) <= 3
        for s in result.snapshots
    )
    for s in result.snapshots:
        assert (
            abs(
                s.total_equity
                - (
                    s.cash
                    + sum(p.quantity * p.market_price for p in s.positions.values())
                )
            )
            < 1e-6
        )
    simulate(
        bars,
        as_of=as_of,
        start=start,
        report=report,
        sessions=sessions,
        provider_version="synthetic",
        output=output,
        execution_id="v2-fixture",
        strategy_version="v2",
    )
    closed = list(csv.DictReader((output / "recent_closed_trades.csv").open()))
    expiry = [r for r in closed if r["instrument"] == "AMZN"]
    assert len(expiry) == 3 and all(int(r["holding_days"]) == 20 for r in expiry)
    rows = list(csv.DictReader((output / "recent_trade_relative.csv").open()))
    assert len(rows) == 9 and all(
        float(r["stock_dividend_cash"]) == 0 and float(r["voo_dividend_factor"]) == 1
        for r in rows
    )
    assert all(r["entry_date"] < report.isoformat() <= r["exit_date"] for r in rows)
    for row in rows:
        exit_date = date.fromisoformat(row["exit_date"])
        assert float(row["voo_exit_price"]) == bars["VOO"][exit_date].open
    zero = {s: bars["VOO"] for s in bars}
    simulate(
        zero,
        as_of=as_of,
        start=start,
        report=report,
        sessions=sessions,
        provider_version="synthetic",
        output=output.parent / "v2-zero",
        execution_id="v2-zero",
        strategy_version="v2",
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
