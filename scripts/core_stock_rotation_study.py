"""Core ETF + Selective Stock Rotation V0.2 study runner (SP-076).

Loads verified Snapshots from datasets/market-data-daily:
  - Core ETF: VOO (user-supplied-voo-20261208)
  - Benchmark (RS only): SPY (yahoo-finance-20261208)
  - 20 US Stocks: yahoo-finance-us-equities-20261224

Executes the fixed V0.2 matrix (E01-E05) plus VOO Buy & Hold baseline
and writes separated canonical research outputs and execution metadata.

Usage:
    uv run --locked --project frameworks/selective-prediction \\
      python scripts/core_stock_rotation_study.py \\
      --data-rights-confirmed --execution-id v02-run-1
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import statistics
import subprocess
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

try:
    from selective_prediction.core_rotation import (
        CoreRotationConfig,
        CoreStockRotationStrategy,
        DailyBar,
        compute_round_trip_trades,
    )
    from selective_prediction.data import load_prices
    from selective_prediction.portfolio_evaluation import PortfolioEvaluator

    _HAS_FRAMEWORK = True
except ModuleNotFoundError:
    _HAS_FRAMEWORK = False

EXPERIMENTS: tuple[dict[str, Any], ...] = (
    {"id": "E01", "dd": 0.10, "tp": 0.05, "sl": None, "hold": 10},
    {"id": "E02", "dd": 0.15, "tp": 0.05, "sl": None, "hold": 10},
    {"id": "E03", "dd": 0.20, "tp": 0.05, "sl": None, "hold": 10},
    {"id": "E04", "dd": 0.15, "tp": 0.05, "sl": 0.05, "hold": 10},
    {"id": "E05", "dd": 0.15, "tp": 0.05, "sl": 0.08, "hold": 10},
)

VOO_SNAPSHOT = "user-supplied-voo-20261208"
SPY_SNAPSHOT = "yahoo-finance-20261208"
STOCKS_SNAPSHOT = "yahoo-finance-us-equities-20261224"

DISCLOSURES: dict[str, str] = {
    "survivorship_bias": (
        "The 20 US equity universe is a present-day selection with survivorship bias; "
        "it cannot support an unbiased historical stock-selection backtest."
    ),
    "point_in_time": "unverified",
    "left_censoring": (
        "Running ATH Close begins at each stock's earliest available bar in the snapshot "
        "(2016-01-04 for 19 stocks, 2023-09-14 for ARM); earlier peaks are unobserved."
    ),
    "daily_bar_ambiguity": (
        "Daily OHLC bars do not record intraday ordering; same-day TP and SL touches "
        "resolve conservatively in favor of stop-loss after open-gap checks."
    ),
    "event_correlation": (
        "Multiple drawdown signals occurring during market-wide selloffs are correlated "
        "and are not independent trials."
    ),
    "in_sample_selection": (
        "This full-period run is exploratory in-sample analysis and does not constitute "
        "out-of-sample evidence or live-trading qualification."
    ),
}


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_daily_bars(
    csv_path: Path, manifest_path: Path, member: str | None = None
) -> tuple[dict[date, DailyBar], dict[str, Any]]:
    # Verify byte integrity via existing Framework load_prices
    _, prov = load_prices(csv_path, manifest_path, "Close", member=member)
    bars: dict[date, DailyBar] = {}
    with csv_path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            d = date.fromisoformat(row["Date"])
            bars[d] = DailyBar(
                session_date=d,
                open=float(row["Open"]),
                high=float(row["High"]),
                low=float(row["Low"]),
                close=float(row["Close"]),
                adj_close=float(row["Adj Close"]),
                dividend=float(row["Dividends"] or 0.0) if "Dividends" in row else 0.0,
                split_ratio=float(row["Stock Splits"] or 0.0)
                if "Stock Splits" in row
                else 0.0,
            )
    return bars, prov


def _git_head(repo_root: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo_root, text=True
        )
        return out.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _annual_returns(result_batch: Any) -> dict[int, float]:
    by_year: dict[int, list[float]] = defaultdict(list)
    prev_eq: float | None = None
    for snap in result_batch.snapshots:
        yr = snap.session_date.year
        if prev_eq is None:
            ret = snap.total_equity / result_batch.initial_capital - 1.0
        else:
            ret = snap.total_equity / prev_eq - 1.0 if prev_eq > 0 else 0.0
        by_year[yr].append(ret)
        prev_eq = snap.total_equity
    out: dict[int, float] = {}
    for yr, rets in sorted(by_year.items()):
        w = 1.0
        for r in rets:
            w *= 1.0 + r
        out[yr] = w - 1.0
    return out


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _rotation_window_contribution(
    strat_batch: Any, base_batch: Any
) -> tuple[float, int]:
    """Sum daily excess return over sessions where at least one stock position is held."""
    w_strat = 1.0
    w_base = 1.0
    active_days = 0
    prev_s: float | None = None
    prev_b: float | None = None
    for ss, sb in zip(strat_batch.snapshots, base_batch.snapshots, strict=True):
        if prev_s is not None and prev_b is not None:
            rs = ss.total_equity / prev_s - 1.0 if prev_s > 0 else 0.0
            rb = sb.total_equity / prev_b - 1.0 if prev_b > 0 else 0.0
            if ss.diagnostics.get("stock_slot_count", 0) > 0:
                w_strat *= 1.0 + rs
                w_base *= 1.0 + rb
                active_days += 1
        prev_s = ss.total_equity
        prev_b = sb.total_equity
    return w_strat - w_base, active_days


def run_study(args: argparse.Namespace) -> Path:
    repo_root = args.repo_root.expanduser().resolve()
    ds_dir = repo_root / "datasets" / "market-data-daily"

    voo_manifest = ds_dir / "snapshots" / f"{VOO_SNAPSHOT}.yaml"
    voo_csv = ds_dir / "files" / VOO_SNAPSHOT / "etfs" / "VOO.csv"
    spy_manifest = ds_dir / "snapshots" / f"{SPY_SNAPSHOT}.yaml"
    spy_csv = ds_dir / "files" / SPY_SNAPSHOT / "etfs" / "SPY.csv"
    stocks_manifest = ds_dir / "snapshots" / f"{STOCKS_SNAPSHOT}.yaml"
    stocks_dir = ds_dir / "files" / STOCKS_SNAPSHOT / "stocks"

    voo_bars, voo_prov = _load_daily_bars(voo_csv, voo_manifest, member=None)
    spy_bars, spy_prov = _load_daily_bars(spy_csv, spy_manifest, member="etfs/SPY.csv")

    stock_bars: dict[str, dict[date, DailyBar]] = {}
    stock_provs: dict[str, dict[str, Any]] = {}
    for p in sorted(stocks_dir.glob("*.csv")):
        sym = p.stem
        bars, prov = _load_daily_bars(p, stocks_manifest, member=f"stocks/{p.name}")
        stock_bars[sym] = bars
        stock_provs[sym] = prov

    common_dates = sorted(
        d for d in voo_bars if d in spy_bars and args.start <= d <= args.end
    )
    if not common_dates:
        raise SystemExit("No common trading dates in requested range.")
    calendar = tuple(common_dates)

    out_dir = (
        args.output_dir.expanduser().resolve()
        if args.output_dir is not None
        else repo_root / "outputs" / "local" / "core_stock_rotation" / args.execution_id
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    evaluator = PortfolioEvaluator(risk_free_rate=0.0)

    # Baseline: VOO Buy & Hold
    base_cfg = CoreRotationConfig(
        drawdown_threshold=0.15,
        take_profit_pct=0.05,
        stop_loss_pct=None,
        max_holding_days=10,
        position_weight=args.position_weight,
        max_positions=args.max_positions,
        fee_bps=args.fee_bps,
        sell_tax_bps=args.sell_tax_bps,
        slippage_bps=args.slippage_bps,
        min_fee=args.min_fee,
        strategy_id="VOO_BH",
        portfolio_id="core_stock_rotation_v02",
    )
    base_batch = CoreStockRotationStrategy(base_cfg).run_core_buy_and_hold(
        calendar=calendar,
        core_bars=voo_bars,
        initial_capital=args.initial_capital,
        strategy_id="VOO_BH",
    )
    base_metrics = {m.name: m.value for m in evaluator.evaluate(base_batch).items}
    base_annual = _annual_returns(base_batch)

    summary_rows: list[dict[str, Any]] = [
        {
            "experiment": "VOO_BH",
            "drawdown_threshold": "",
            "take_profit_pct": "",
            "stop_loss_pct": "",
            "max_holding_days": "",
            "twr": f"{base_metrics['twr']:.8f}",
            "annualized_twr": f"{base_metrics['annualized_twr']:.8f}",
            "cagr": f"{base_metrics['cagr']:.8f}",
            "excess_ann_twr_pp": "0.0000",
            "mdd": f"{base_metrics['mdd']:.8f}",
            "annualized_volatility": f"{base_metrics['annualized_volatility']:.8f}",
            "sharpe": f"{base_metrics['sharpe']:.6f}",
            "round_trip_trades": 0,
            "win_rate": "",
            "avg_holding_days": "",
            "avg_trade_return": "",
            "total_transaction_cost": f"{base_metrics['total_transaction_cost']:.4f}",
            "turnover": f"{base_metrics['turnover']:.6f}",
            "slot_utilization": "0.000000",
            "avg_stock_exposure": "0.000000",
            "max_stock_exposure": "0.000000",
            "active_days": 0,
            "active_window_excess_twr": "0.000000",
            "exit_reasons_json": "{}",
        }
    ]

    annual_rows: list[dict[str, Any]] = []
    stock_rows: list[dict[str, Any]] = []
    canonical_files: list[Path] = []

    exp_annuals: dict[str, dict[int, float]] = {}

    for spec in EXPERIMENTS:
        exp_id = spec["id"]
        cfg = CoreRotationConfig(
            drawdown_threshold=spec["dd"],
            take_profit_pct=spec["tp"],
            stop_loss_pct=spec["sl"],
            max_holding_days=spec["hold"],
            position_weight=args.position_weight,
            max_positions=args.max_positions,
            fee_bps=args.fee_bps,
            sell_tax_bps=args.sell_tax_bps,
            slippage_bps=args.slippage_bps,
            min_fee=args.min_fee,
            strategy_id=exp_id,
            portfolio_id="core_stock_rotation_v02",
        )
        batch = CoreStockRotationStrategy(cfg).run(
            calendar=calendar,
            core_bars=voo_bars,
            benchmark_bars=spy_bars,
            stock_bars=stock_bars,
            initial_capital=args.initial_capital,
        )
        metrics = {m.name: m.value for m in evaluator.evaluate(batch).items}
        cmp = {
            m.name: m.value for m in evaluator.compare_baseline(batch, base_batch).items
        }
        exp_annuals[exp_id] = _annual_returns(batch)
        rt_trades = compute_round_trip_trades(batch, core_symbol="VOO")

        # Write per-experiment trades CSV
        trades_csv = out_dir / f"trades_{exp_id}.csv"
        trade_fields = [
            "instrument",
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
        ]
        _write_csv(
            trades_csv,
            [
                {k: (f"{v:.6f}" if isinstance(v, float) else v) for k, v in tr.items()}
                for tr in rt_trades
            ],
            trade_fields,
        )
        canonical_files.append(trades_csv)

        win_rate = (
            sum(1 for t in rt_trades if t["net_return"] > 0) / len(rt_trades)
            if rt_trades
            else 0.0
        )
        avg_hold = (
            statistics.mean(t["holding_days"] for t in rt_trades) if rt_trades else 0.0
        )
        avg_ret = (
            statistics.mean(t["net_return"] for t in rt_trades) if rt_trades else 0.0
        )
        slot_util = (
            statistics.mean(
                s.diagnostics["stock_slot_count"] / cfg.max_positions
                for s in batch.snapshots
            )
            if batch.snapshots
            else 0.0
        )
        avg_stk_exp = (
            statistics.mean(s.diagnostics["stock_exposure"] for s in batch.snapshots)
            if batch.snapshots
            else 0.0
        )
        max_stk_exp = (
            max(s.diagnostics["stock_exposure"] for s in batch.snapshots)
            if batch.snapshots
            else 0.0
        )
        active_excess, active_days = _rotation_window_contribution(batch, base_batch)
        reason_counts: dict[str, int] = defaultdict(int)
        for t in rt_trades:
            reason_counts[t["exit_reason"]] += 1

        summary_rows.append(
            {
                "experiment": exp_id,
                "drawdown_threshold": f"{spec['dd']:.2f}",
                "take_profit_pct": f"{spec['tp']:.2f}",
                "stop_loss_pct": "none" if spec["sl"] is None else f"{spec['sl']:.2f}",
                "max_holding_days": spec["hold"],
                "twr": f"{metrics['twr']:.8f}",
                "annualized_twr": f"{metrics['annualized_twr']:.8f}",
                "cagr": f"{metrics['cagr']:.8f}",
                "excess_ann_twr_pp": f"{cmp['excess_annualized_twr'] * 100.0:.4f}",
                "mdd": f"{metrics['mdd']:.8f}",
                "annualized_volatility": f"{metrics['annualized_volatility']:.8f}",
                "sharpe": f"{metrics['sharpe']:.6f}",
                "round_trip_trades": len(rt_trades),
                "win_rate": f"{win_rate:.6f}",
                "avg_holding_days": f"{avg_hold:.4f}",
                "avg_trade_return": f"{avg_ret:.6f}",
                "total_transaction_cost": f"{metrics['total_transaction_cost']:.4f}",
                "turnover": f"{metrics['turnover']:.6f}",
                "slot_utilization": f"{slot_util:.6f}",
                "avg_stock_exposure": f"{avg_stk_exp:.6f}",
                "max_stock_exposure": f"{max_stk_exp:.6f}",
                "active_days": active_days,
                "active_window_excess_twr": f"{active_excess:.6f}",
                "exit_reasons_json": json.dumps(
                    dict(sorted(reason_counts.items())), separators=(",", ":")
                ),
            }
        )

        # Per-stock breakdown
        by_stock: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for tr in rt_trades:
            by_stock[tr["instrument"]].append(tr)
        for sym in sorted(stock_bars.keys()):
            trs = by_stock.get(sym, [])
            if not trs:
                stock_rows.append(
                    {
                        "experiment": exp_id,
                        "instrument": sym,
                        "trades": 0,
                        "win_rate": "",
                        "avg_holding_days": "",
                        "avg_net_return": "",
                        "total_gross_pnl": "0.0000",
                        "total_net_pnl": "0.0000",
                        "total_cost": "0.0000",
                    }
                )
            else:
                stock_rows.append(
                    {
                        "experiment": exp_id,
                        "instrument": sym,
                        "trades": len(trs),
                        "win_rate": f"{sum(1 for t in trs if t['net_return'] > 0) / len(trs):.6f}",
                        "avg_holding_days": f"{statistics.mean(t['holding_days'] for t in trs):.4f}",
                        "avg_net_return": f"{statistics.mean(t['net_return'] for t in trs):.6f}",
                        "total_gross_pnl": f"{sum(t['gross_pnl'] for t in trs):.4f}",
                        "total_net_pnl": f"{sum(t['net_pnl'] for t in trs):.4f}",
                        "total_cost": f"{sum(t['total_cost'] for t in trs):.4f}",
                    }
                )

    for yr in sorted(base_annual.keys()):
        row: dict[str, Any] = {"year": yr, "VOO_BH": f"{base_annual[yr]:.6f}"}
        for spec in EXPERIMENTS:
            eid = spec["id"]
            val = exp_annuals[eid][yr]
            row[eid] = f"{val:.6f}"
            row[f"{eid}_excess_pp"] = f"{(val - base_annual[yr]) * 100.0:.4f}"
        annual_rows.append(row)

    summary_csv = out_dir / "summary.csv"
    _write_csv(summary_csv, summary_rows, list(summary_rows[0].keys()))
    canonical_files.append(summary_csv)

    annual_csv = out_dir / "annual_returns.csv"
    _write_csv(annual_csv, annual_rows, list(annual_rows[0].keys()))
    canonical_files.append(annual_csv)

    stock_csv = out_dir / "stock_breakdown.csv"
    _write_csv(stock_csv, stock_rows, list(stock_rows[0].keys()))
    canonical_files.append(stock_csv)

    canonical_hashes = {
        p.name: _sha256_file(p) for p in sorted(canonical_files, key=lambda x: x.name)
    }
    canonical_hashes_path = out_dir / "canonical_hashes.json"
    canonical_hashes_path.write_text(
        json.dumps(canonical_hashes, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    run_meta = {
        "execution_id": args.execution_id,
        "executed_at_utc": datetime.now(UTC).isoformat(),
        "commit_sha": _git_head(repo_root),
        "mode": "exploration",
        "point_in_time": "unverified",
        "period": {
            "start": calendar[0].isoformat(),
            "end": calendar[-1].isoformat(),
            "sessions": len(calendar),
        },
        "parameters": {
            "initial_capital": args.initial_capital,
            "position_weight": args.position_weight,
            "max_positions": args.max_positions,
            "rs_short_window": 20,
            "rs_long_window": 60,
            "fee_bps": args.fee_bps,
            "sell_tax_bps": args.sell_tax_bps,
            "slippage_bps": args.slippage_bps,
            "min_fee": args.min_fee,
            "core_symbol": "VOO",
            "benchmark_symbol": "SPY",
            "dividend_mode": "reinvest_at_close_zero_cost",
            "apply_splits": False,
            "exit_sweep_timing": "exit_session_close_to_core",
        },
        "snapshots": {
            "VOO": voo_prov,
            "SPY": spy_prov,
            "stocks_manifest": STOCKS_SNAPSHOT,
            "stock_count": len(stock_provs),
            "stock_digests": {
                sym: p["input_digest"] for sym, p in sorted(stock_provs.items())
            },
        },
        "disclosures": DISCLOSURES,
    }
    run_json = out_dir / "run.json"
    run_json.write_text(
        json.dumps(run_meta, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    checksums = {
        p.name: _sha256_file(p)
        for p in sorted(out_dir.iterdir(), key=lambda x: x.name)
        if p.is_file() and p.name != "checksums.json"
    }
    (out_dir / "checksums.json").write_text(
        json.dumps(checksums, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return out_dir


def parse_args() -> argparse.Namespace:
    default_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(
        description="Core ETF + Selective Stock Rotation V0.2 study runner"
    )
    parser.add_argument("--repo-root", type=Path, default=default_root)
    parser.add_argument("--data-rights-confirmed", action="store_true")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2016, 1, 4))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 7))
    parser.add_argument("--initial-capital", type=float, default=100_000.0)
    parser.add_argument("--position-weight", type=float, default=0.10)
    parser.add_argument("--max-positions", type=int, default=4)
    parser.add_argument("--fee-bps", type=float, default=5.0)
    parser.add_argument("--sell-tax-bps", type=float, default=0.0)
    parser.add_argument("--slippage-bps", type=float, default=5.0)
    parser.add_argument("--min-fee", type=float, default=0.0)
    parser.add_argument("--execution-id", default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args()
    if not args.data_rights_confirmed:
        parser.error("Confirm applicable data-use rights with --data-rights-confirmed")
    if args.start > args.end:
        parser.error("--start must not follow --end")
    if not (0.0 < args.position_weight <= 1.0):
        parser.error("--position-weight must be in (0, 1]")
    if args.max_positions < 1:
        parser.error("--max-positions must be >= 1")
    if args.position_weight * args.max_positions > 1.0 + 1e-12:
        parser.error("--position-weight * --max-positions must not exceed 1.0")
    if args.execution_id is None:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        args.execution_id = f"{stamp}-{uuid4().hex[:8]}"
    return args


def main() -> None:
    import sys

    args = parse_args()
    if not _HAS_FRAMEWORK:
        project_dir = (
            args.repo_root.expanduser().resolve()
            / "frameworks"
            / "selective-prediction"
        )
        cmd = [
            "uv",
            "run",
            "--locked",
            "--project",
            str(project_dir),
            "python",
            str(Path(__file__).resolve()),
            *sys.argv[1:],
        ]
        raise SystemExit(subprocess.call(cmd))
    out_dir = run_study(args)
    print(f"Wrote study outputs to {out_dir}")


if __name__ == "__main__":
    main()
