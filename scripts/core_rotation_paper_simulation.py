"""Rolling U85 paper simulation (CSRPS-001/002), never a live trading client.

Run through the manual REW caller or:
  uv run --locked --project frameworks/selective-prediction --extra paper-simulation
    python -m scripts.core_rotation_paper_simulation --as-of <UTC ISO instant>
    --execution-id <id> --output outputs/local/core_rotation_paper/<id>
    --data-rights-confirmed --publish-results-confirmed

Fresh yfinance daily inputs are held in memory; trade reports are derived
simulation output and require separate publication rights. A rolling six-month
ATH replay is deliberately not a replication of the long-history study.
"""

from __future__ import annotations

import argparse
import calendar as civil_calendar
import csv
import hashlib
import json
import math
import re
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

WEIGHTS = {"S2": 0.20, "S3": 0.15, "S4": 0.25}
ALIASES = {"BRK.B": "BRK-B", "CTL": "LUMN", "PCLN": "BKNG"}
CLASSIFICATION = "rolling_historical_paper_simulation"
LIMITATIONS = (
    (
        "Six-month left-truncated running ATH and RS warmup; starts with fresh VOO, "
        "not the historical continuous portfolio or a forward holdout."
    ),
    (
        "Fixed partial U85; historical membership and point-in-time availability "
        "unverified. No real holdings, orders or brokerage execution."
    ),
    (
        "Daily OHLC approximations, fractional shares, simulated gaps, fees and "
        "slippage; no guarantee of tradability or stop price."
    ),
    (
        "Yahoo data may revise; normalized in-memory input hashes are recorded but "
        "raw prices are not retained or redistributed."
    ),
)
TRADE_FIELDS = (
    "strategy",
    "instrument",
    "provider_symbol",
    "decision_date",
    "execution_date",
    "side",
    "quantity_delta",
    "execution_price",
    "notional",
    "fee_amount",
    "slippage_amount",
    "tax_amount",
    "reason",
)
ROUND_FIELDS = (
    "strategy",
    "instrument",
    "provider_symbol",
    "decision_date",
    "entry_date",
    "exit_date",
    "holding_days",
    "entry_price",
    "exit_price",
    "entry_notional",
    "exit_notional",
    "gross_pnl",
    "net_pnl",
    "gross_return",
    "net_return",
    "total_cost",
    "exit_reason",
)
OPEN_FIELDS = (
    "strategy",
    "instrument",
    "provider_symbol",
    "entry_date",
    "quantity",
    "entry_price",
    "market_price",
    "actual_weight",
    "holding_sessions",
)
HOLDING_FIELDS = (
    "strategy",
    "valuation_date",
    "instrument",
    "provider_symbol",
    "asset_type",
    "quantity",
    "market_price",
    "market_value",
    "actual_weight",
    "entry_date",
    "entry_price",
)
METRIC_FIELDS = (
    "strategy",
    "position_weight",
    "final_equity",
    "twr",
    "cagr",
    "mdd",
    "total_transaction_cost",
    "trade_count",
    "recent_fill_count",
    "recent_stock_entry_count",
    "recent_closed_trade_count",
    "open_stock_count",
)


def subtract_months(day: date, months: int) -> date:
    month_index = day.year * 12 + day.month - 1 - months
    year, month = divmod(month_index, 12)
    month += 1
    return date(year, month, min(day.day, civil_calendar.monthrange(year, month)[1]))


def member_mapping() -> dict[str, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.core_stock_rotation_study",
            "--list-universe",
            "U85",
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=True,
    )
    members = json.loads(proc.stdout)
    if len(members) != 85 or len(set(members)) != 85:
        raise ValueError("U85 member mapping must contain exactly 85 distinct equities")
    mapping = {
        symbol: ALIASES.get(symbol, symbol) for symbol in ["VOO", "SPY", *members]
    }
    if len(set(mapping.values())) != 87:
        raise ValueError("Provider ticker mapping is not one-to-one")
    return mapping


def windows(as_of: datetime) -> tuple[date, date, tuple[date, ...]]:
    """Resolve New York calendar windows and completed market sessions."""
    import pandas_market_calendars as mcal

    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    anchor = as_of.astimezone(ZoneInfo("America/New_York")).date()
    start, report = subtract_months(anchor, 6), subtract_months(anchor, 3)
    schedule = mcal.get_calendar("NYSE").schedule(start_date=start, end_date=anchor)
    complete = schedule[schedule["market_close"] + timedelta(hours=1) <= as_of]
    sessions = tuple(stamp.date() for stamp in complete.index)
    if not sessions or len(sessions) < 61:
        raise ValueError("Insufficient completed NYSE sessions in six-month window")
    if not any(day >= report for day in sessions):
        raise ValueError("No completed sessions in reporting window")
    return start, report, sessions


def download_bars(as_of: datetime):
    import yfinance as yf
    from selective_prediction.core_rotation import DailyBar

    start, report, sessions = windows(as_of)
    mapping = member_mapping()
    raw = yf.download(
        list(mapping.values()),
        start=start.isoformat(),
        end=(sessions[-1] + timedelta(days=1)).isoformat(),
        interval="1d",
        auto_adjust=False,
        actions=True,
        repair=False,
        keepna=True,
        prepost=False,
        group_by="ticker",
        multi_level_index=True,
        threads=8,
        progress=False,
        ignore_tz=True,
        timeout=20,
    )
    if raw is None or raw.empty:
        raise ValueError("Yahoo Finance returned no daily bars")
    output = {}
    columns = ("Open", "High", "Low", "Close", "Adj Close", "Dividends", "Stock Splits")
    for symbol, provider in mapping.items():
        try:
            frame = raw[provider]
        except KeyError as exc:
            raise ValueError(f"Missing required provider member: {symbol}") from exc
        if not set(columns) <= set(frame.columns):
            raise ValueError(f"Missing required daily fields: {symbol}")
        series = {}
        for idx, row in frame.iterrows():
            day = idx.date()
            if day not in sessions:
                # Provider must not supply rows outside the requested completed calendar.
                if not row[list(columns)].isna().all():
                    raise ValueError(f"Unexpected non-session bar: {symbol} {day}")
                continue
            if day in series:
                raise ValueError(f"Duplicate daily bar: {symbol} {day}")
            values = [float(row[key]) for key in columns]
            if not all(math.isfinite(v) for v in values):
                raise ValueError(f"Missing or invalid daily field: {symbol} {day}")
            series[day] = DailyBar(day, *values)
        output[symbol] = series
    return output, start, report, sessions, yf.__version__


def validate_inputs(bars, sessions):
    """Validate all fixed members, exact calendar and causal OHLC invariants."""
    mapping = member_mapping()
    if set(bars) != set(mapping) or tuple(sorted(set(sessions))) != tuple(sessions):
        raise ValueError("Incomplete member set or invalid session calendar")
    expected = set(sessions)
    members = {}
    for instrument, provider in mapping.items():
        series = bars[instrument]
        if set(series) != expected:
            raise ValueError(f"Incomplete session coverage: {instrument}")
        normalized = []
        for day in sessions:
            b = series[day]
            prices = (b.open, b.high, b.low, b.close, b.adj_close)
            if (
                b.session_date != day
                or not all(math.isfinite(x) and x > 0 for x in prices)
                or b.low > min(b.open, b.close)
                or b.high < max(b.open, b.close)
                or b.low > b.high
                or not math.isfinite(b.dividend)
                or b.dividend < 0
                or not math.isfinite(b.split_ratio)
                or b.split_ratio < 0
            ):
                raise ValueError(f"Invalid bar: {instrument} {day}")
            normalized.append([day.isoformat(), *prices, b.dividend, b.split_ratio])
        digest = hashlib.sha256(
            json.dumps(normalized, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest()
        members[instrument] = {
            "provider_symbol": provider,
            "rows": len(series),
            "sha256": digest,
        }
    return members


def _write_csv(path, fields, rows):
    with path.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _write_json(path, value):
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, allow_nan=False, sort_keys=True)
        handle.write("\n")


def simulate(
    bars, *, as_of, start, report, sessions, provider_version, output, execution_id
):
    """Replay all three configurations on one validated, continuous input window."""
    import pandas_market_calendars as mcal
    from selective_prediction.core_rotation import (
        CoreRotationConfig,
        CoreStockRotationStrategy,
        compute_round_trip_trades,
    )
    from selective_prediction.portfolio_evaluation import PortfolioEvaluator

    if (start, report, sessions) != windows(as_of):
        raise ValueError(
            "Fixture or provider window does not match the completed NYSE calendar"
        )
    sources = validate_inputs(bars, sessions)
    if output.exists():
        raise ValueError("Output already exists; use a new execution ID")
    output.mkdir(parents=True)
    mapping = member_mapping()
    metrics, fills, round_trips, open_positions = [], [], [], []
    final_holdings = []
    for strategy, weight in WEIGHTS.items():
        cfg = CoreRotationConfig(
            strategy_id=strategy,
            portfolio_id=strategy,
            drawdown_threshold=0.15,
            take_profit_pct=0.05,
            stop_loss_pct=0.08,
            max_holding_days=20,
            position_weight=weight,
            max_positions=3,
            fee_bps=5.0,
            slippage_bps=5.0,
            sell_tax_bps=0.0,
            min_fee=0.0,
            close_signal_policy="dd_once_window10",
        )
        result = CoreStockRotationStrategy(cfg).run(
            calendar=sessions,
            core_bars=bars["VOO"],
            benchmark_bars=bars["SPY"],
            stock_bars={sym: bars[sym] for sym in mapping if sym not in ("VOO", "SPY")},
            initial_capital=100_000.0,
        )
        recent = [
            trade
            for trade in result.trades
            if report <= trade.execution_date <= sessions[-1]
        ]
        for trade in recent:
            fills.append(
                {
                    "strategy": strategy,
                    "provider_symbol": mapping[trade.instrument],
                    **asdict(trade),
                }
            )
        closed = [
            row
            for row in compute_round_trip_trades(result)
            if date.fromisoformat(row["exit_date"]) >= report
        ]
        for row in closed:
            round_trips.append(
                {
                    "strategy": strategy,
                    "provider_symbol": mapping[row["instrument"]],
                    **row,
                }
            )
        active = [
            position
            for sym, position in result.snapshots[-1].positions.items()
            if sym != "VOO" and position.quantity > 0
        ]
        for position in active:
            open_positions.append(
                {
                    "strategy": strategy,
                    "provider_symbol": mapping[position.instrument],
                    **asdict(position),
                }
            )
        final_snapshot = result.snapshots[-1]
        equity = final_snapshot.total_equity
        if not math.isfinite(equity) or equity <= 0.0:
            raise ValueError(f"Invalid final equity: {strategy}")
        for symbol, position in sorted(final_snapshot.positions.items()):
            if position.quantity == 0:
                continue
            if position.quantity < 0 or position.market_price is None:
                raise ValueError(
                    f"Invalid final simulated position: {strategy} {symbol}"
                )
            final_holdings.append(
                {
                    "strategy": strategy,
                    "valuation_date": final_snapshot.session_date,
                    "instrument": symbol,
                    "provider_symbol": mapping[symbol],
                    "asset_type": "core" if symbol == "VOO" else "stock",
                    "quantity": position.quantity,
                    "market_price": position.market_price,
                    "market_value": position.quantity * position.market_price,
                    "actual_weight": position.actual_weight,
                    "entry_date": position.entry_date,
                    "entry_price": position.entry_price,
                }
            )
        final_holdings.append(
            {
                "strategy": strategy,
                "valuation_date": final_snapshot.session_date,
                "instrument": "CASH",
                "provider_symbol": "",
                "asset_type": "cash",
                "quantity": None,
                "market_price": None,
                "market_value": final_snapshot.cash,
                "actual_weight": final_snapshot.cash / equity,
                "entry_date": None,
                "entry_price": None,
            }
        )
        values = {
            metric.name: metric.value
            for metric in PortfolioEvaluator().evaluate(result).items
        }
        metrics.append(
            {
                "strategy": strategy,
                "position_weight": weight,
                **values,
                "recent_fill_count": len(recent),
                "recent_stock_entry_count": sum(
                    t.instrument != "VOO" and t.side == "buy" for t in recent
                ),
                "recent_closed_trade_count": len(closed),
                "open_stock_count": len(active),
            }
        )
    # Sort by chronological execution, retaining the engine's within-day order.
    fills.sort(key=lambda row: (row["execution_date"], row["strategy"]))
    round_trips.sort(
        key=lambda row: (row["exit_date"], row["strategy"], row["instrument"])
    )
    _write_csv(output / "recent_trades.csv", TRADE_FIELDS, fills)
    _write_csv(output / "recent_closed_trades.csv", ROUND_FIELDS, round_trips)
    _write_csv(output / "open_positions.csv", OPEN_FIELDS, open_positions)
    _write_csv(output / "metrics.csv", METRIC_FIELDS, metrics)
    _write_csv(output / "final_holdings.csv", HOLDING_FIELDS, final_holdings)
    _write_json(
        output / "run.json",
        {
            "execution_id": execution_id,
            "classification": CLASSIFICATION,
            "as_of": as_of.astimezone(UTC).isoformat(),
            "request_start": start.isoformat(),
            "first_session": sessions[0].isoformat(),
            "last_session": sessions[-1].isoformat(),
            "report_start": report.isoformat(),
            "session_count": len(sessions),
            "calendar": {
                "name": "NYSE",
                "version": mcal.__version__,
                "close_buffer_minutes": 60,
                "sessions_sha256": hashlib.sha256(
                    json.dumps([d.isoformat() for d in sessions]).encode()
                ).hexdigest(),
            },
            "provider": "Yahoo Finance via yfinance",
            "provider_version": provider_version,
            "member_count": len(sources),
            "members": sources,
            "strategies": WEIGHTS,
            "parameters": {
                "universe": "U85",
                "drawdown_threshold": 0.15,
                "take_profit_pct": 0.05,
                "stop_loss_pct": 0.08,
                "max_holding_days": 20,
                "max_positions": 3,
                "close_signal_policy": "dd_once_window10",
                "fee_bps": 5,
                "slippage_bps": 5,
                "initial_capital": 100000,
                "apply_splits": False,
                "dividend_timing": "eod_positions",
            },
            "limitations": LIMITATIONS,
        },
    )
    _write_json(
        output / "checksums.json",
        {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(output.iterdir())
            if p.is_file()
        },
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", required=True, type=datetime.fromisoformat)
    parser.add_argument("--execution-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--data-rights-confirmed", action="store_true")
    parser.add_argument("--publish-results-confirmed", action="store_true")
    args = parser.parse_args(argv)
    try:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", args.execution_id):
            raise ValueError("Invalid execution ID")
        expected = (
            Path.cwd() / "outputs" / "local" / "core_rotation_paper" / args.execution_id
        )
        if args.output.resolve() != expected.resolve():
            raise ValueError("Output must use the isolated REW execution directory")
        if args.as_of.tzinfo is None:
            raise ValueError("as_of must include a timezone")
        if args.dry_run:
            print("Dry run: fixed S2/S3/S4; no market requests or outputs.")
            return 0
        if not (args.data_rights_confirmed and args.publish_results_confirmed):
            raise ValueError("Both data-use and publication rights must be confirmed")
        if args.output.exists():
            raise ValueError("Output already exists")
        bars, start, report, sessions, version = download_bars(args.as_of)
        simulate(
            bars,
            as_of=args.as_of,
            start=start,
            report=report,
            sessions=sessions,
            provider_version=version,
            output=args.output,
            execution_id=args.execution_id,
        )
        return 0
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Paper simulation blocked: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
