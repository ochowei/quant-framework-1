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
EXPANSION_STOCKS_SNAPSHOT = "yahoo-finance-u100-expansion-partial-20261231"

# Single runtime-authoritative nested universe definitions (preserving exact manifest filenames)
_U20_TICKERS: tuple[str, ...] = (
    "AAPL",
    "MSFT",
    "GOOGL",
    "META",
    "AMZN",
    "ORCL",
    "CRM",
    "NOW",
    "NVDA",
    "AMD",
    "AVGO",
    "ARM",
    "QCOM",
    "TSM",
    "INTC",
    "MU",
    "ASML",
    "AMAT",
    "LRCX",
    "KLAC",
)
_U38_EXTRA_TICKERS: tuple[str, ...] = (
    "DIS",
    "PG",
    "XOM",
    "WFC",
    "JNJ",
    "GE",
    "T",
    "DUK",
    "HD",
    "KO",
    "CVX",
    "BRK.B",
    "PFE",
    "MMM",
    "VZ",
    "NEE",
    "CMCSA",
    "PEP",
)
_U56_EXTRA_TICKERS: tuple[str, ...] = (
    "SLB",
    "JPM",
    "GILD",
    "BA",
    "CTL",
    "D",
    "MCD",
    "PM",
    "COP",
    "BAC",
    "MRK",
    "UNP",
    "LYB",
    "SO",
    "SBUX",
    "CVS",
    "OXY",
    "C",
)
_U85_EXTRA_TICKERS: tuple[str, ...] = (
    "UNH",
    "HON",
    "AEP",
    "NKE",
    "MO",
    "KMI",
    "AIG",
    "ECL",
    "PCG",
    "LOW",
    "WMT",
    "EOG",
    "GS",
    "AMGN",
    "UPS",
    "EXC",
    "PCLN",
    "PSX",
    "USB",
    "LMT",
    "PPG",
    "SRE",
    "MDLZ",
    "AXP",
    "SHW",
    "PPL",
    "F",
    "COST",
    "HAL",
)

_U20_MEMBERS: tuple[tuple[str, str], ...] = tuple(
    (sym, STOCKS_SNAPSHOT) for sym in _U20_TICKERS
)
_U38_MEMBERS: tuple[tuple[str, str], ...] = _U20_MEMBERS + tuple(
    (sym, EXPANSION_STOCKS_SNAPSHOT) for sym in _U38_EXTRA_TICKERS
)
_U56_MEMBERS: tuple[tuple[str, str], ...] = _U38_MEMBERS + tuple(
    (sym, EXPANSION_STOCKS_SNAPSHOT) for sym in _U56_EXTRA_TICKERS
)
_U85_MEMBERS: tuple[tuple[str, str], ...] = _U56_MEMBERS + tuple(
    (sym, EXPANSION_STOCKS_SNAPSHOT) for sym in _U85_EXTRA_TICKERS
)

UNIVERSE_MEMBERS: dict[str, tuple[tuple[str, str], ...]] = {
    "U20": _U20_MEMBERS,
    "U38": _U38_MEMBERS,
    "U56": _U56_MEMBERS,
    "U85": _U85_MEMBERS,
}

UNIVERSE_REFERENCE_FULL: dict[str, str] = {
    "U20": "U20",
    "U38": "U40",
    "U56": "U60",
    "U85": "U100",
}

EXPERIMENTS_BY_ID: dict[str, dict[str, Any]] = {e["id"]: e for e in EXPERIMENTS}
DEFAULT_EXPERIMENTS = "E01,E02,E03,E04,E05"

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

PARTIAL_DISCLOSURES: dict[str, str] = {
    "partial_universe": (
        "Expanded universes (U38/U56/U85) are PARTIAL subsets of the approved "
        "U40/U60/U100 candidate lists; missing tickers remain pending data fixes "
        "or historical availability."
    ),
    "data_availability_bias": (
        "PARTIAL expansion inclusion reflects currently verified free-source data "
        "availability and introduces availability/survivorship bias; results are "
        "exploratory only and not unbiased or out-of-sample evidence."
    ),
}


def parse_experiments(raw: str) -> tuple[dict[str, Any], ...]:
    """Parse and validate a comma-separated subset of E01-E05."""
    tokens = [tok.strip() for tok in raw.split(",")]
    if not raw.strip() or any(not tok for tok in tokens):
        raise ValueError("--experiments must be a non-empty comma-separated list")
    seen: set[str] = set()
    selected: list[dict[str, Any]] = []
    for tok in tokens:
        if tok not in EXPERIMENTS_BY_ID:
            valid = ", ".join(EXPERIMENTS_BY_ID.keys())
            raise ValueError(f"Unknown experiment '{tok}'; valid values: {valid}")
        if tok in seen:
            raise ValueError(f"Duplicate experiment '{tok}' in --experiments")
        seen.add(tok)
        selected.append(EXPERIMENTS_BY_ID[tok])
    return tuple(selected)


def _load_manifest_info(manifest_path: Path) -> tuple[str, set[str]]:
    """Load manifest SHA-256 and registered member paths."""
    import yaml

    if not manifest_path.is_file():
        raise SystemExit(f"Snapshot manifest not found: {manifest_path}")
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"Invalid snapshot manifest: {manifest_path}")
    manifest_sha = str(data.get("sha256", ""))
    members = {
        str(m["path"])
        for m in (data.get("members") or [])
        if isinstance(m, dict) and "path" in m
    }
    return manifest_sha, members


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

    if args.universe not in UNIVERSE_MEMBERS:
        raise SystemExit(
            f"Unknown universe '{args.universe}'; valid values: "
            + ", ".join(UNIVERSE_MEMBERS.keys())
        )
    selected_experiments = parse_experiments(args.experiments)
    selected_exp_ids = [spec["id"] for spec in selected_experiments]
    universe_members = UNIVERSE_MEMBERS[args.universe]

    seen_syms: set[str] = set()
    for sym, _ in universe_members:
        if sym in seen_syms:
            raise SystemExit(f"Duplicate ticker '{sym}' in universe '{args.universe}'")
        seen_syms.add(sym)

    out_dir = (
        args.output_dir.expanduser().resolve()
        if args.output_dir is not None
        else repo_root / "outputs" / "local" / "core_stock_rotation" / args.execution_id
    )
    if out_dir.exists() and any(out_dir.iterdir()):
        raise SystemExit(
            f"Refusing to write into non-empty output directory: {out_dir}"
        )

    voo_manifest = ds_dir / "snapshots" / f"{VOO_SNAPSHOT}.yaml"
    voo_csv = ds_dir / "files" / VOO_SNAPSHOT / "etfs" / "VOO.csv"
    spy_manifest = ds_dir / "snapshots" / f"{SPY_SNAPSHOT}.yaml"
    spy_csv = ds_dir / "files" / SPY_SNAPSHOT / "etfs" / "SPY.csv"

    voo_bars, voo_prov = _load_daily_bars(voo_csv, voo_manifest, member=None)
    spy_bars, spy_prov = _load_daily_bars(spy_csv, spy_manifest, member="etfs/SPY.csv")

    manifest_cache: dict[str, tuple[Path, str, set[str]]] = {}
    stock_manifests: dict[str, dict[str, str]] = {}
    stock_sources: dict[str, dict[str, str]] = {}
    stock_bars: dict[str, dict[date, DailyBar]] = {}
    stock_provs: dict[str, dict[str, Any]] = {}

    for sym, snap_id in sorted(universe_members, key=lambda item: item[0]):
        if snap_id not in manifest_cache:
            m_path = ds_dir / "snapshots" / f"{snap_id}.yaml"
            m_sha, m_members = _load_manifest_info(m_path)
            manifest_cache[snap_id] = (m_path, m_sha, m_members)
            stock_manifests[snap_id] = {
                "path": f"datasets/market-data-daily/snapshots/{snap_id}.yaml",
                "sha256": m_sha,
            }
        m_path, _, m_members = manifest_cache[snap_id]
        member_rel = f"stocks/{sym}.csv"
        if member_rel not in m_members:
            raise SystemExit(
                f"Member '{member_rel}' is not registered in manifest '{snap_id}'"
            )
        csv_path = ds_dir / "files" / snap_id / member_rel
        if not csv_path.is_file():
            raise SystemExit(f"Missing member CSV: {csv_path}")
        bars, prov = _load_daily_bars(csv_path, m_path, member=member_rel)
        stock_bars[sym] = bars
        stock_provs[sym] = prov
        stock_sources[sym] = {
            "snapshot_id": snap_id,
            "member": member_rel,
            "manifest_path": f"datasets/market-data-daily/snapshots/{snap_id}.yaml",
            "input_digest": prov["input_digest"],
        }

    common_dates = sorted(
        d for d in voo_bars if d in spy_bars and args.start <= d <= args.end
    )
    if not common_dates:
        raise SystemExit("No common trading dates in requested range.")
    calendar = tuple(common_dates)
    calendar_days = (calendar[-1] - calendar[0]).days
    calendar_years = calendar_days / 365.25 if calendar_days > 0 else 0.0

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
    exp_diagnostics: dict[str, dict[str, Any]] = {}

    for spec in selected_experiments:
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

        # Diagnostics derived from existing PortfolioResultBatch records
        entry_trades = [
            t
            for t in batch.trades
            if t.instrument != "VOO"
            and t.side == "buy"
            and t.reason == "drawdown_signal_entry"
        ]
        entries_by_stock: dict[str, int] = defaultdict(int)
        for t in entry_trades:
            entries_by_stock[t.instrument] += 1

        # Per-stock breakdown
        by_stock: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for tr in rt_trades:
            by_stock[tr["instrument"]].append(tr)
        per_stock_diag: dict[str, dict[str, int]] = {}
        for sym in sorted(stock_bars.keys()):
            trs = by_stock.get(sym, [])
            sym_entries = entries_by_stock.get(sym, 0)
            per_stock_diag[sym] = {
                "actual_entries": sym_entries,
                "round_trip_trades": len(trs),
                "unclosed_entries_at_end": sym_entries - len(trs),
            }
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

        total_candidates = sum(
            s.diagnostics.get("candidate_count", 0) for s in batch.snapshots
        )
        total_selected = sum(
            s.diagnostics.get("selected_count", 0) for s in batch.snapshots
        )
        discarded_slot_limit = sum(
            1
            for d in batch.decisions
            for r in d.reasons.values()
            if r == "discarded_slot_limit"
        )
        slot_limited_days = sum(
            1 for d in batch.decisions if "discarded_slot_limit" in d.reasons.values()
        )
        actual_entries = len(entry_trades)
        exp_diagnostics[exp_id] = {
            "actual_entries": actual_entries,
            "annualized_entries": (
                actual_entries / calendar_years if calendar_years > 0 else None
            ),
            "round_trip_trades": len(rt_trades),
            "unclosed_entries_at_end": actual_entries - len(rt_trades),
            "win_rate": win_rate if rt_trades else None,
            "avg_holding_days": avg_hold if rt_trades else None,
            "avg_trade_return": avg_ret if rt_trades else None,
            "total_candidates": total_candidates,
            "total_selected": total_selected,
            "discarded_slot_limit": discarded_slot_limit,
            "slot_limited_days": slot_limited_days,
            "per_stock": per_stock_diag,
        }

    for yr in sorted(base_annual.keys()):
        row: dict[str, Any] = {"year": yr, "VOO_BH": f"{base_annual[yr]:.6f}"}
        for spec in selected_experiments:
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

    is_partial = args.universe != "U20"
    disclosures = dict(DISCLOSURES)
    if is_partial:
        disclosures.update(PARTIAL_DISCLOSURES)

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
            "universe": args.universe,
            "experiments": selected_exp_ids,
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
            "stock_manifests": stock_manifests,
            "universe": {
                "id": args.universe,
                "members": [sym for sym, _ in universe_members],
                "member_count": len(universe_members),
                "is_partial": is_partial,
                "reference_full_universe": UNIVERSE_REFERENCE_FULL[args.universe],
            },
            "stock_count": len(stock_provs),
            "stock_digests": {
                sym: p["input_digest"] for sym, p in sorted(stock_provs.items())
            },
            "stock_sources": stock_sources,
        },
        "disclosures": disclosures,
    }
    run_json = out_dir / "run.json"
    run_json.write_text(
        json.dumps(run_meta, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    diagnostics_meta = {
        "execution_id": args.execution_id,
        "universe": args.universe,
        "period": {
            "start": calendar[0].isoformat(),
            "end": calendar[-1].isoformat(),
            "sessions": len(calendar),
            "calendar_days": calendar_days,
            "calendar_years": calendar_years,
        },
        "counterfactual_stock_excess_vs_voo": (
            "not_derivable_from_existing_batch_records"
        ),
        "experiments": exp_diagnostics,
    }
    diagnostics_json = out_dir / "diagnostics.json"
    diagnostics_json.write_text(
        json.dumps(diagnostics_meta, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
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


_CSR_ID_LOCKED_UNIVERSE = "U20"
_CSR_ID_LOCKED_START = date(2016, 1, 4)
_CSR_ID_LOCKED_END = date(2026, 12, 7)
_CSR_ID_LOCKED_INITIAL_CAPITAL = 100_000.0
_CSR_ID_LOCKED_FEE_BPS = 5.0
_CSR_ID_LOCKED_SELL_TAX_BPS = 0.0
_CSR_ID_LOCKED_SLIPPAGE_BPS = 5.0
_CSR_ID_LOCKED_MIN_FEE = 0.0


def _build_csr_id_v01_matrix() -> list[dict[str, Any]]:
    """Build the fixed 60-configuration CSR-ID V0.1 exploratory matrix (D05)."""
    exps = (
        {"id": "E01", "dd": 0.10, "tp": 0.05, "sl": None, "hold": 10},
        {"id": "E02", "dd": 0.15, "tp": 0.05, "sl": None, "hold": 10},
        {"id": "E03", "dd": 0.20, "tp": 0.05, "sl": None, "hold": 10},
    )
    sizings = (
        {"id": "A", "weight": 0.10, "max_pos": 4},
        {"id": "B", "weight": 0.15, "max_pos": 3},
    )
    specs: list[dict[str, Any]] = []
    # Primary 24 runs: B0, B1, ID-F1, ID-F2
    for exp in exps:
        for sz in sizings:
            specs.append(
                {
                    "run_id": f"B0_{exp['id']}_{sz['id']}",
                    "group": "primary",
                    "variant": "B0",
                    "exp": exp,
                    "sizing": sz,
                    "kwargs": {
                        "entry_mode": "close_signal_next_open",
                        "rs_timing": "signal_close",
                        "funding_mode": "legacy_open",
                        "voo_funding_price": "open",
                        "intraday_path_mode": "conservative",
                        "require_rs20_eligible": False,
                        "allow_partial_allocation": True,
                        "sizing_basis": "open_equity",
                        "calendar_aligned_rs": False,
                    },
                }
            )
            specs.append(
                {
                    "run_id": f"B1_{exp['id']}_{sz['id']}",
                    "group": "primary",
                    "variant": "B1",
                    "exp": exp,
                    "sizing": sz,
                    "kwargs": {
                        "entry_mode": "close_signal_next_open",
                        "rs_timing": "prior_close",
                        "funding_mode": "legacy_open",
                        "voo_funding_price": "open",
                        "intraday_path_mode": "conservative",
                        "require_rs20_eligible": False,
                        "allow_partial_allocation": True,
                        "sizing_basis": "open_equity",
                        "calendar_aligned_rs": False,
                    },
                }
            )
            for label, fmode in (
                ("ID_F1", "conditional_f1"),
                ("ID_F2", "prefunded_f2"),
            ):
                specs.append(
                    {
                        "run_id": f"{label}_{exp['id']}_{sz['id']}",
                        "group": "primary",
                        "variant": label,
                        "exp": exp,
                        "sizing": sz,
                        "kwargs": {
                            "entry_mode": "intraday_limit_touch",
                            "rs_timing": "prior_close",
                            "funding_mode": fmode,
                            "voo_funding_price": "open",
                            "intraday_path_mode": "conservative",
                            "require_rs20_eligible": True,
                            "allow_partial_allocation": False,
                            "sizing_basis": "prev_close_equity",
                            "calendar_aligned_rs": True,
                        },
                    }
                )
    # Sensitivity A (12 runs): ID-F1 VOO funding price low / high
    for exp in exps:
        for sz in sizings:
            for vpx in ("low", "high"):
                specs.append(
                    {
                        "run_id": f"ID_F1_voo{vpx}_{exp['id']}_{sz['id']}",
                        "group": "voo_price_sensitivity",
                        "variant": f"ID_F1_voo{vpx}",
                        "exp": exp,
                        "sizing": sz,
                        "kwargs": {
                            "entry_mode": "intraday_limit_touch",
                            "rs_timing": "prior_close",
                            "funding_mode": "conditional_f1",
                            "voo_funding_price": vpx,
                            "intraday_path_mode": "conservative",
                            "require_rs20_eligible": True,
                            "allow_partial_allocation": False,
                            "sizing_basis": "prev_close_equity",
                            "calendar_aligned_rs": True,
                        },
                    }
                )
    # Sensitivity B (24 runs): ID-F1 and ID-F2 with ohlc / olhc paths
    for exp in exps:
        for sz in sizings:
            for label, fmode in (
                ("ID_F1", "conditional_f1"),
                ("ID_F2", "prefunded_f2"),
            ):
                for pmode in ("ohlc", "olhc"):
                    specs.append(
                        {
                            "run_id": f"{label}_{pmode}_{exp['id']}_{sz['id']}",
                            "group": "path_sensitivity",
                            "variant": f"{label}_{pmode}",
                            "exp": exp,
                            "sizing": sz,
                            "kwargs": {
                                "entry_mode": "intraday_limit_touch",
                                "rs_timing": "prior_close",
                                "funding_mode": fmode,
                                "voo_funding_price": "open",
                                "intraday_path_mode": pmode,
                                "require_rs20_eligible": True,
                                "allow_partial_allocation": False,
                                "sizing_basis": "prev_close_equity",
                                "calendar_aligned_rs": True,
                            },
                        }
                    )
    for s in specs:
        if s["variant"].startswith("ID_"):
            s["kwargs"]["dividend_timing"] = "pre_trade_holdings"
        else:
            s["kwargs"]["dividend_timing"] = "eod_positions"
    run_ids = [s["run_id"] for s in specs]
    if len(specs) != 60 or len(set(run_ids)) != 60:
        raise ValueError(
            f"CSR-ID V0.1 matrix must have exactly 60 unique runs; "
            f"got {len(specs)} ({len(set(run_ids))} unique)"
        )
    group_counts: dict[str, int] = defaultdict(int)
    for s in specs:
        group_counts[s["group"]] += 1
    expected_groups = {
        "primary": 24,
        "voo_price_sensitivity": 12,
        "path_sensitivity": 24,
    }
    if dict(group_counts) != expected_groups:
        raise ValueError(
            f"CSR-ID V0.1 matrix group counts mismatch: "
            f"{dict(group_counts)} != {expected_groups}"
        )
    return specs


def _run_csr_id_v01_internal(
    *,
    repo_root: Path,
    output_dir: Path,
    execution_id: str,
    start: date = _CSR_ID_LOCKED_START,
    end: date = _CSR_ID_LOCKED_END,
    initial_capital: float = _CSR_ID_LOCKED_INITIAL_CAPITAL,
    fee_bps: float = _CSR_ID_LOCKED_FEE_BPS,
    sell_tax_bps: float = _CSR_ID_LOCKED_SELL_TAX_BPS,
    slippage_bps: float = _CSR_ID_LOCKED_SLIPPAGE_BPS,
    min_fee: float = _CSR_ID_LOCKED_MIN_FEE,
) -> Path:
    """Internal helper allowing short-period regression tests without relaxing CLI locks."""
    ns = argparse.Namespace(
        repo_root=repo_root,
        universe=_CSR_ID_LOCKED_UNIVERSE,
        start=start,
        end=end,
        initial_capital=initial_capital,
        fee_bps=fee_bps,
        sell_tax_bps=sell_tax_bps,
        slippage_bps=slippage_bps,
        min_fee=min_fee,
        execution_id=execution_id,
        output_dir=output_dir,
    )
    return run_csr_id_v01_study(ns, _enforce_locked_cli=False)


def run_csr_id_v01_study(
    args: argparse.Namespace, *, _enforce_locked_cli: bool = True
) -> Path:
    """Execute the fixed 60-configuration CSR-ID V0.1 exploratory study (SP-078)."""
    if _enforce_locked_cli:
        if args.universe != _CSR_ID_LOCKED_UNIVERSE:
            raise SystemExit(
                f"CSR-ID V0.1 is locked to universe {_CSR_ID_LOCKED_UNIVERSE}; got '{args.universe}'"
            )
        if args.start != _CSR_ID_LOCKED_START or args.end != _CSR_ID_LOCKED_END:
            raise SystemExit(
                f"CSR-ID V0.1 is locked to period {_CSR_ID_LOCKED_START}..{_CSR_ID_LOCKED_END}; "
                f"got {args.start}..{args.end}"
            )
        if args.initial_capital != _CSR_ID_LOCKED_INITIAL_CAPITAL:
            raise SystemExit(
                f"CSR-ID V0.1 is locked to initial_capital={_CSR_ID_LOCKED_INITIAL_CAPITAL}; "
                f"got {args.initial_capital}"
            )
        if (
            args.fee_bps != _CSR_ID_LOCKED_FEE_BPS
            or args.sell_tax_bps != _CSR_ID_LOCKED_SELL_TAX_BPS
            or args.slippage_bps != _CSR_ID_LOCKED_SLIPPAGE_BPS
            or args.min_fee != _CSR_ID_LOCKED_MIN_FEE
        ):
            raise SystemExit(
                "CSR-ID V0.1 is locked to fee_bps=5.0, sell_tax_bps=0.0, "
                "slippage_bps=5.0, min_fee=0.0"
            )
    repo_root = args.repo_root.expanduser().resolve()
    ds_dir = repo_root / "datasets" / "market-data-daily"
    if args.universe != _CSR_ID_LOCKED_UNIVERSE:
        raise SystemExit(
            f"CSR-ID V0.1 is locked to universe {_CSR_ID_LOCKED_UNIVERSE}; got '{args.universe}'"
        )

    out_dir = (
        args.output_dir.expanduser().resolve()
        if args.output_dir is not None
        else repo_root / "outputs" / "local" / "core_stock_rotation" / args.execution_id
    )
    if out_dir.exists() and any(out_dir.iterdir()):
        raise SystemExit(
            f"Refusing to write into non-empty output directory: {out_dir}"
        )

    voo_manifest = ds_dir / "snapshots" / f"{VOO_SNAPSHOT}.yaml"
    voo_csv = ds_dir / "files" / VOO_SNAPSHOT / "etfs" / "VOO.csv"
    spy_manifest = ds_dir / "snapshots" / f"{SPY_SNAPSHOT}.yaml"
    spy_csv = ds_dir / "files" / SPY_SNAPSHOT / "etfs" / "SPY.csv"

    voo_bars, voo_prov = _load_daily_bars(voo_csv, voo_manifest, member=None)
    spy_bars, spy_prov = _load_daily_bars(spy_csv, spy_manifest, member="etfs/SPY.csv")

    universe_members = UNIVERSE_MEMBERS["U20"]
    m_path = ds_dir / "snapshots" / f"{STOCKS_SNAPSHOT}.yaml"
    m_sha, m_members = _load_manifest_info(m_path)
    stock_bars: dict[str, dict[date, DailyBar]] = {}
    stock_provs: dict[str, dict[str, Any]] = {}
    stock_sources: dict[str, dict[str, str]] = {}

    for sym, snap_id in sorted(universe_members, key=lambda item: item[0]):
        member_rel = f"stocks/{sym}.csv"
        if member_rel not in m_members:
            raise SystemExit(
                f"Member '{member_rel}' is not registered in manifest '{snap_id}'"
            )
        csv_path = ds_dir / "files" / snap_id / member_rel
        if not csv_path.is_file():
            raise SystemExit(f"Missing member CSV: {csv_path}")
        bars, prov = _load_daily_bars(csv_path, m_path, member=member_rel)
        stock_bars[sym] = bars
        stock_provs[sym] = prov
        stock_sources[sym] = {
            "snapshot_id": snap_id,
            "member": member_rel,
            "manifest_path": f"datasets/market-data-daily/snapshots/{snap_id}.yaml",
            "input_digest": prov["input_digest"],
        }

    common_dates = sorted(
        d for d in voo_bars if d in spy_bars and args.start <= d <= args.end
    )
    if not common_dates:
        raise SystemExit("No common trading dates in requested range.")
    calendar = tuple(common_dates)
    calendar_days = (calendar[-1] - calendar[0]).days
    calendar_years = calendar_days / 365.25 if calendar_days > 0 else 0.0

    out_dir.mkdir(parents=True, exist_ok=True)
    evaluator = PortfolioEvaluator(risk_free_rate=0.0)

    base_cfg = CoreRotationConfig(
        drawdown_threshold=0.15,
        take_profit_pct=0.05,
        stop_loss_pct=None,
        max_holding_days=10,
        position_weight=0.10,
        max_positions=4,
        fee_bps=args.fee_bps,
        sell_tax_bps=args.sell_tax_bps,
        slippage_bps=args.slippage_bps,
        min_fee=args.min_fee,
        strategy_id="VOO_BH",
        portfolio_id="csr_id_v01",
    )
    base_batch = CoreStockRotationStrategy(base_cfg).run_core_buy_and_hold(
        calendar=calendar,
        core_bars=voo_bars,
        initial_capital=args.initial_capital,
        strategy_id="VOO_BH",
    )
    base_metrics = {m.name: m.value for m in evaluator.evaluate(base_batch).items}
    base_cagr = base_metrics["cagr"]
    base_mdd = base_metrics["mdd"]
    base_avg_voo = (
        statistics.mean(s.diagnostics["voo_exposure"] for s in base_batch.snapshots)
        if base_batch.snapshots
        else 0.0
    )
    base_avg_cash = (
        statistics.mean(
            s.cash / s.total_equity if s.total_equity > 0 else 0.0
            for s in base_batch.snapshots
        )
        if base_batch.snapshots
        else 0.0
    )

    summary_rows: list[dict[str, Any]] = [
        {
            "run_id": "VOO_BH",
            "group": "baseline",
            "variant": "VOO_BH",
            "experiment": "VOO_BH",
            "sizing": "",
            "position_weight": "",
            "max_positions": "",
            "cagr": f"{base_cagr:.8f}",
            "delta_cagr_vs_voo_pp": "0.0000",
            "delta_cagr_vs_b0_pp": "",
            "mdd": f"{base_mdd:.8f}",
            "delta_mdd_vs_voo_pp": "0.0000",
            "annualized_volatility": f"{base_metrics['annualized_volatility']:.8f}",
            "sharpe": f"{base_metrics['sharpe']:.6f}",
            "actual_entries": 0,
            "round_trip_trades": 0,
            "annualized_entries": "0.0000",
            "avg_holding_days": "",
            "win_rate": "",
            "total_transaction_cost": f"{base_metrics['total_transaction_cost']:.4f}",
            "turnover": f"{base_metrics['turnover']:.6f}",
            "avg_stock_exposure": "0.000000",
            "avg_voo_exposure": f"{base_avg_voo:.6f}",
            "avg_cash_ratio": f"{base_avg_cash:.6f}",
            "slot_utilization": "0.000000",
            "max_stock_exposure": "0.000000",
            "daily_entry_notional_total": "0.0000",
            "avg_annual_entry_notional": "0.0000",
            "avg_annual_entry_notional_pct_equity": "0.000000",
            "voo_funding_transfer_cost": f"{base_metrics['total_transaction_cost']:.4f}",
            "same_day_round_trip_count": 0,
            "f2_zero_fill_round_trip_cost": "0.0000",
            "exit_reasons_json": "{}",
        }
    ]

    matrix = _build_csr_id_v01_matrix()
    b0_cagr_by_key: dict[tuple[str, str], float] = {}
    canonical_files: list[Path] = []
    run_diagnostics: dict[str, dict[str, Any]] = {}

    for item in matrix:
        run_id = item["run_id"]
        exp = item["exp"]
        sz = item["sizing"]
        cfg = CoreRotationConfig(
            drawdown_threshold=exp["dd"],
            take_profit_pct=exp["tp"],
            stop_loss_pct=exp["sl"],
            max_holding_days=exp["hold"],
            position_weight=sz["weight"],
            max_positions=sz["max_pos"],
            fee_bps=args.fee_bps,
            sell_tax_bps=args.sell_tax_bps,
            slippage_bps=args.slippage_bps,
            min_fee=args.min_fee,
            strategy_id=run_id,
            portfolio_id="csr_id_v01",
            **item["kwargs"],
        )
        batch = CoreStockRotationStrategy(cfg).run(
            calendar=calendar,
            core_bars=voo_bars,
            benchmark_bars=spy_bars,
            stock_bars=stock_bars,
            initial_capital=args.initial_capital,
        )
        metrics = {m.name: m.value for m in evaluator.evaluate(batch).items}
        cagr = metrics["cagr"]
        mdd = metrics["mdd"]
        if item["variant"] == "B0":
            b0_cagr_by_key[(exp["id"], sz["id"])] = cagr
        b0_ref = b0_cagr_by_key.get((exp["id"], sz["id"]), cagr)

        rt_trades = compute_round_trip_trades(batch, core_symbol="VOO")
        trades_csv = out_dir / f"trades_{run_id}.csv"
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

        entry_trades = [
            t for t in batch.trades if t.instrument != "VOO" and t.side == "buy"
        ]
        actual_entries = len(entry_trades)
        ann_entries = actual_entries / calendar_years if calendar_years > 0 else 0.0
        win_rate = (
            sum(1 for t in rt_trades if t["net_return"] > 0) / len(rt_trades)
            if rt_trades
            else 0.0
        )
        avg_hold = (
            statistics.mean(t["holding_days"] for t in rt_trades) if rt_trades else 0.0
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
        avg_voo_exp = (
            statistics.mean(s.diagnostics["voo_exposure"] for s in batch.snapshots)
            if batch.snapshots
            else 0.0
        )
        avg_cash = (
            statistics.mean(
                s.cash / s.total_equity if s.total_equity > 0 else 0.0
                for s in batch.snapshots
            )
            if batch.snapshots
            else 0.0
        )
        reason_counts: dict[str, int] = defaultdict(int)
        for t in rt_trades:
            reason_counts[t["exit_reason"]] += 1

        # Compute uniformly from actual stock buy PortfolioTrade records across ALL modes (FIX-03)
        daily_entry_notional_total = sum(t.notional for t in entry_trades)
        avg_annual_entry_notional = (
            daily_entry_notional_total / calendar_years if calendar_years > 0 else 0.0
        )
        avg_daily_equity = (
            statistics.mean(s.total_equity for s in batch.snapshots)
            if batch.snapshots
            else 0.0
        )
        avg_annual_entry_notional_pct_equity = (
            avg_annual_entry_notional / avg_daily_equity
            if avg_daily_equity > 0
            else 0.0
        )
        voo_funding_transfer_cost = sum(
            t.fee_amount + t.tax_amount + t.slippage_amount
            for t in batch.trades
            if t.instrument == "VOO" and t.reason != "initial_core_allocation"
        )
        days_with_entry = len({t.execution_date for t in entry_trades})
        same_day_rt_count = sum(
            1 for t in rt_trades if t["entry_date"] == t["exit_date"]
        )
        f2_zero_fill_cost = sum(
            s.diagnostics.get("f2_zero_fill_round_trip_cost", 0.0)
            for s in batch.snapshots
        )

        summary_rows.append(
            {
                "run_id": run_id,
                "group": item["group"],
                "variant": item["variant"],
                "experiment": exp["id"],
                "sizing": sz["id"],
                "position_weight": f"{sz['weight']:.2f}",
                "max_positions": sz["max_pos"],
                "cagr": f"{cagr:.8f}",
                "delta_cagr_vs_voo_pp": f"{(cagr - base_cagr) * 100.0:.4f}",
                "delta_cagr_vs_b0_pp": f"{(cagr - b0_ref) * 100.0:.4f}",
                "mdd": f"{mdd:.8f}",
                "delta_mdd_vs_voo_pp": f"{(mdd - base_mdd) * 100.0:.4f}",
                "annualized_volatility": f"{metrics['annualized_volatility']:.8f}",
                "sharpe": f"{metrics['sharpe']:.6f}",
                "actual_entries": actual_entries,
                "round_trip_trades": len(rt_trades),
                "annualized_entries": f"{ann_entries:.4f}",
                "avg_holding_days": f"{avg_hold:.4f}" if rt_trades else "",
                "win_rate": f"{win_rate:.6f}" if rt_trades else "",
                "total_transaction_cost": f"{metrics['total_transaction_cost']:.4f}",
                "turnover": f"{metrics['turnover']:.6f}",
                "avg_stock_exposure": f"{avg_stk_exp:.6f}",
                "avg_voo_exposure": f"{avg_voo_exp:.6f}",
                "avg_cash_ratio": f"{avg_cash:.6f}",
                "slot_utilization": f"{slot_util:.6f}",
                "max_stock_exposure": f"{max_stk_exp:.6f}",
                "daily_entry_notional_total": f"{daily_entry_notional_total:.4f}",
                "avg_annual_entry_notional": f"{avg_annual_entry_notional:.4f}",
                "avg_annual_entry_notional_pct_equity": f"{avg_annual_entry_notional_pct_equity:.6f}",
                "voo_funding_transfer_cost": f"{voo_funding_transfer_cost:.4f}",
                "same_day_round_trip_count": same_day_rt_count,
                "f2_zero_fill_round_trip_cost": f"{f2_zero_fill_cost:.4f}",
                "exit_reasons_json": json.dumps(
                    dict(sorted(reason_counts.items())), separators=(",", ":")
                ),
            }
        )

        run_diagnostics[run_id] = {
            "group": item["group"],
            "variant": item["variant"],
            "experiment": exp["id"],
            "sizing": sz["id"],
            "actual_entries": actual_entries,
            "round_trip_trades": len(rt_trades),
            "unclosed_entries_at_end": actual_entries - len(rt_trades),
            "annualized_entries": ann_entries,
            "total_intraday_drawdown_events": sum(
                s.diagnostics.get("intraday_events_total", 0) for s in batch.snapshots
            ),
            "filled_events": sum(
                s.diagnostics.get("intraday_events_filled", 0) for s in batch.snapshots
            ),
            "already_held_events": sum(
                s.diagnostics.get("intraday_events_already_held", 0)
                for s in batch.snapshots
            ),
            "rs_history_insufficient_events": sum(
                s.diagnostics.get("intraday_events_rs_insufficient", 0)
                for s in batch.snapshots
            ),
            "touched_not_selected_events": sum(
                s.diagnostics.get("intraday_events_touched_not_selected", 0)
                for s in batch.snapshots
            ),
            "opening_gap_funding_ambiguity_events": sum(
                s.diagnostics.get("opening_gap_funding_ambiguity", 0)
                for s in batch.snapshots
            ),
            "insufficient_funds_events": sum(
                s.diagnostics.get("intraday_events_insufficient_funds", 0)
                for s in batch.snapshots
            ),
            "invalid_bar_events": sum(
                s.diagnostics.get("invalid_bar_events", 0) for s in batch.snapshots
            ),
            "extra_vs_close_signal_events": sum(
                s.diagnostics.get("extra_vs_close_signal_events", 0)
                for s in batch.snapshots
            ),
            "preselected_no_touch": sum(
                s.diagnostics.get("preselected_no_touch", 0) for s in batch.snapshots
            ),
            "preselected_invalid_bar": sum(
                s.diagnostics.get("preselected_invalid_bar", 0) for s in batch.snapshots
            ),
            "tp_order_ambiguous_count": sum(
                s.diagnostics.get("tp_order_ambiguous_count", 0)
                for s in batch.snapshots
            ),
            "same_day_round_trip_count": same_day_rt_count,
            "f2_zero_fill_round_trip_cost": f2_zero_fill_cost,
            "f2_zero_fill_days": sum(
                1
                for s in batch.snapshots
                if s.diagnostics.get("f2_zero_fill_round_trip_cost", 0.0) > 0.0
            ),
            "voo_funding_transfer_cost": voo_funding_transfer_cost,
            "daily_stock_entry_notional_total": daily_entry_notional_total,
            "avg_annual_entry_notional": avg_annual_entry_notional,
            "avg_annual_entry_notional_pct_equity": avg_annual_entry_notional_pct_equity,
            "days_with_stock_entry": days_with_entry,
            "mean_daily_entry_notional_on_entry_days": (
                daily_entry_notional_total / days_with_entry
                if days_with_entry > 0
                else 0.0
            ),
        }

    summary_csv = out_dir / "summary.csv"
    _write_csv(summary_csv, summary_rows, list(summary_rows[0].keys()))
    canonical_files.append(summary_csv)

    canonical_hashes = {
        p.name: _sha256_file(p) for p in sorted(canonical_files, key=lambda x: x.name)
    }
    (out_dir / "canonical_hashes.json").write_text(
        json.dumps(canonical_hashes, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    run_meta = {
        "execution_id": args.execution_id,
        "study_mode": "csr-id-v01",
        "executed_at_utc": datetime.now(UTC).isoformat(),
        "commit_sha": _git_head(repo_root),
        "mode": "exploration",
        "point_in_time": "unverified",
        "period": {
            "start": calendar[0].isoformat(),
            "end": calendar[-1].isoformat(),
            "sessions": len(calendar),
            "calendar_days": calendar_days,
            "calendar_years": calendar_years,
        },
        "parameters": {
            "universe": "U20",
            "matrix_count": len(matrix),
            "initial_capital": args.initial_capital,
            "fee_bps": args.fee_bps,
            "sell_tax_bps": args.sell_tax_bps,
            "slippage_bps": args.slippage_bps,
            "min_fee": args.min_fee,
            "core_symbol": "VOO",
            "benchmark_symbol": "SPY",
            "dividend_mode": "reinvest_at_close_zero_cost",
            "apply_splits": False,
        },
        "snapshots": {
            "VOO": voo_prov,
            "SPY": spy_prov,
            "stocks_manifest": STOCKS_SNAPSHOT,
            "stocks_manifest_sha256": m_sha,
            "stock_count": len(stock_provs),
            "stock_sources": stock_sources,
        },
        "disclosures": {
            **DISCLOSURES,
            "limit_touch_fill": (
                "Daily OHLC limit-touch fill approximation (Open<=Limit -> Open; "
                "Open>Limit>=Low -> Limit) does not guarantee real market fills."
            ),
            "intraday_paths": (
                "O->H->L->C and O->L->H->C are hypothetical paths only; they do not "
                "represent actual intraday ordering or complete performance bounds."
            ),
            "funding_simulation": (
                "F1/F2 cross-asset VOO funding models are simulation approximations "
                "and do not establish live broker conditional-order or settlement feasibility."
            ),
            "voo_funding_proxy_limitation": (
                "F1 intraday VOO sale prices (Open, Low, High) are hypothetical daily-bar "
                "proxies, not synchronized intraday quotes or executable cross-asset fills."
            ),
            "extra_vs_close_signal_events_definition": (
                "Count of valid first-in-episode intraday drawdown touch events "
                "(prev_ath exists, episode not previously triggered, valid OHLC, Low <= Limit(T)) "
                "that recovered above Limit(T) by session close (Close > Limit(T)), so the "
                "original T-close strategy would not have fired a signal on day T."
            ),
            "confounding_factors": (
                "Performance differences between B0/B1 and ID-F1/ID-F2 reflect multiple "
                "simultaneous differences—not solely intraday entry timing: pre-market "
                "RS20 eligibility filtering, calendar-aligned RS, no partial allocation, "
                "prev_close_equity sizing basis, pre-trade dividend attribution, pre-selection "
                "discarding unselected touches, and VOO funding price proxy assumptions."
            ),
        },
    }
    (out_dir / "run.json").write_text(
        json.dumps(run_meta, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out_dir / "diagnostics.json").write_text(
        json.dumps(
            {
                "execution_id": args.execution_id,
                "study_mode": "csr-id-v01",
                "period": {
                    "start": calendar[0].isoformat(),
                    "end": calendar[-1].isoformat(),
                    "sessions": len(calendar),
                    "calendar_days": calendar_days,
                    "calendar_years": calendar_years,
                },
                "extra_vs_close_signal_events_definition": (
                    "Valid first-in-episode touches with Low <= Limit(T) and Close > Limit(T)."
                ),
                "runs": run_diagnostics,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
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
        description="Core ETF + Selective Stock Rotation V0.2 / CSR-ID V0.1 study runner"
    )
    parser.add_argument("--repo-root", type=Path, default=default_root)
    parser.add_argument("--data-rights-confirmed", action="store_true")
    parser.add_argument(
        "--study-mode",
        choices=("v02", "csr-id-v01"),
        default="v02",
    )
    parser.add_argument(
        "--universe",
        choices=tuple(UNIVERSE_MEMBERS.keys()),
        default="U20",
    )
    parser.add_argument(
        "--experiments",
        default=DEFAULT_EXPERIMENTS,
    )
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
    try:
        parse_experiments(args.experiments)
    except ValueError as exc:
        parser.error(str(exc))
    if args.study_mode == "csr-id-v01":
        if args.universe != _CSR_ID_LOCKED_UNIVERSE:
            parser.error(
                f"CSR-ID V0.1 is locked to --universe {_CSR_ID_LOCKED_UNIVERSE}"
            )
        if args.start != _CSR_ID_LOCKED_START or args.end != _CSR_ID_LOCKED_END:
            parser.error(
                f"CSR-ID V0.1 is locked to {_CSR_ID_LOCKED_START}..{_CSR_ID_LOCKED_END}"
            )
        if args.initial_capital != _CSR_ID_LOCKED_INITIAL_CAPITAL:
            parser.error(
                f"CSR-ID V0.1 is locked to --initial-capital {_CSR_ID_LOCKED_INITIAL_CAPITAL}"
            )
        if (
            args.fee_bps != _CSR_ID_LOCKED_FEE_BPS
            or args.sell_tax_bps != _CSR_ID_LOCKED_SELL_TAX_BPS
            or args.slippage_bps != _CSR_ID_LOCKED_SLIPPAGE_BPS
            or args.min_fee != _CSR_ID_LOCKED_MIN_FEE
        ):
            parser.error(
                "CSR-ID V0.1 is locked to --fee-bps 5.0 --sell-tax-bps 0.0 "
                "--slippage-bps 5.0 --min-fee 0.0"
            )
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
    if args.study_mode == "csr-id-v01":
        out_dir = run_csr_id_v01_study(args)
    else:
        out_dir = run_study(args)
    print(f"Wrote study outputs to {out_dir}")


if __name__ == "__main__":
    main()
