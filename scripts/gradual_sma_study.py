"""Run causal gradual SMA allocation comparison study via the Framework.

Place in scripts/ and run from the quant-framework-1 repository root:
    uv run --locked python -m scripts.gradual_sma_study --help

Evaluates 180 Gradual / Discrete SMA combinations across three MarketProfiles:
  - tw_2x (0050.TW / 00631L.TW, TWD, TWSE Snapshot, 14.25 bps fees + 10 bps sell tax)
  - spy_2x (SPY / SSO, USD, Yahoo Finance Snapshots, 0 bps primary / 10 bps sensitivity)
  - spy_3x (SPY / UPRO, USD, Yahoo Finance Snapshots, 0 bps primary / 10 bps sensitivity)

Matrix:
  - 54 Gradual SMA paths (3 profiles x 2 SMA pairs x 3 bandwidths x 3 frequencies)
  - 54 Matched Discrete SMA ablation paths
  - 72 US 10 bps cost sensitivity paths (36 gradual + 36 discrete across spy_2x, spy_3x)

Plus comparable controls under identical dates, cash flows, dividends, and splits:
  - 51 primary + 34 US 10 bps static allocation controls (17 per profile via `periodic-rebalance`)
  - Three-State Regime Allocation reference (`regime-allocation`, 10/250, 2% buffer)
  - Volatility Targeting reference (`volatility-targeting`, 54 primary + 36 US 10 bps)
  - VOO Buy and Hold core US benchmark (`user-supplied-voo-20261208`)

Outputs are written under outputs/local/gradual_sma_study/<execution-id>/.
Runs with `--exploratory-union` are explicitly exploratory and do not certify
PIT availability, prior freeze, or complete exchange-calendar coverage.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import platform
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

from libs.market_study_profiles import (
    DATASET,
    PROFILES,
    MarketProfile,
    add_common_study_arguments,
    build_profile_snapshot_specs,
    default_repo_root,
    validate_common_study_args,
    validate_profile_dates,
)

ASSET = "gradual_sma_study"
DEFAULT_SMA_PAIRS: tuple[tuple[int, int], ...] = ((10, 250), (20, 200))
DEFAULT_BANDWIDTHS: tuple[float, ...] = (0.02, 0.05, 0.10)
DEFAULT_POLICY_MODES: tuple[str, ...] = ("gradual", "discrete")
DEFAULT_GSA_FREQUENCIES: tuple[str, ...] = ("daily", "weekly", "monthly")
LEVERAGE_MULTIPLES = {"tw_2x": 2.0, "spy_2x": 2.0, "spy_3x": 3.0}


def _common_cli_flags(
    args: argparse.Namespace,
    profile: MarketProfile,
    *,
    buy_fee: float,
    sell_fee: float,
    sell_tax: float,
) -> list[str]:
    end_date = args.end if args.end is not None else profile.coverage_end
    flags = [
        "--price-column",
        "Close",
        "--execution-price-column",
        "Open",
        "--dataset-id",
        DATASET,
        "--currency",
        profile.currency,
        "--timezone",
        profile.timezone,
        "--adjustment-semantics",
        profile.adjustment_semantics,
        "--signal-split-mode",
        profile.signal_split_mode,
        "--initial-capital",
        str(args.initial_capital),
        "--contribution-amount",
        str(args.contribution_amount),
        "--contribution-day",
        str(args.contribution_day),
        "--buy-fee-bps",
        str(buy_fee),
        "--sell-fee-bps",
        str(sell_fee),
        "--sell-tax-bps",
        str(sell_tax),
        "--min-fee",
        str(args.min_fee),
        "--slippage-bps",
        str(args.slippage_bps),
        "--dividend-mode",
        args.dividend_mode,
        "--start",
        args.start.isoformat(),
        "--end",
        end_date.isoformat(),
    ]
    if profile.apply_splits:
        flags.append("--apply-splits")
    if not args.fixed_period:
        flags.extend(
            [
                "--research-start",
                args.research_start.isoformat(),
                "--research-end",
                args.research_end.isoformat(),
            ]
        )
    if args.calendar is not None:
        flags.extend(
            [
                "--calendar",
                str(args.calendar),
                "--calendar-sha256",
                str(args.calendar_sha256),
                "--calendar-mode",
                "explicit",
            ]
        )
    else:
        flags.extend(["--calendar-mode", "observed_union"])
    return flags


def _build_vt_command(
    args: argparse.Namespace,
    profile_name: str,
    profile: MarketProfile,
    out_dir: Path,
    *,
    buy_fee: float,
    sell_fee: float,
    sell_tax: float,
) -> list[str]:
    specs = build_profile_snapshot_specs(args.repo_root, profile, dataset=DATASET)
    cmd = [
        "uv",
        "run",
        "--locked",
        "selective-prediction",
        "volatility-targeting",
        "--signal-prices",
        str(specs["signal"]["prices"]),
        "--signal-manifest",
        str(specs["signal"]["manifest"]),
        "--signal-member",
        str(specs["signal"]["member"]),
        "--signal-instrument",
        str(specs["signal"]["instrument"]),
        "--base-prices",
        str(specs["base"]["prices"]),
        "--base-manifest",
        str(specs["base"]["manifest"]),
        "--base-member",
        str(specs["base"]["member"]),
        "--base-instrument",
        str(specs["base"]["instrument"]),
        "--leveraged-prices",
        str(specs["leveraged"]["prices"]),
        "--leveraged-manifest",
        str(specs["leveraged"]["manifest"]),
        "--leveraged-member",
        str(specs["leveraged"]["member"]),
        "--leveraged-instrument",
        str(specs["leveraged"]["instrument"]),
        "--leverage-multiple",
        str(LEVERAGE_MULTIPLES[profile_name]),
        "--target-volatilities",
        *[str(v) for v in args.target_volatilities],
        "--lookback-windows",
        *[str(w) for w in args.lookback_windows],
        "--vt-frequencies",
        *args.rebalance_frequencies,
        "--rebalance-timing",
        args.rebalance_timing,
        "--rebalance-tolerance",
        str(args.rebalance_tolerance),
        "--output",
        str(out_dir),
    ]
    cmd.extend(
        _common_cli_flags(
            args, profile, buy_fee=buy_fee, sell_fee=sell_fee, sell_tax=sell_tax
        )
    )
    return cmd


def _build_static_command(
    args: argparse.Namespace,
    profile: MarketProfile,
    out_dir: Path,
    *,
    buy_fee: float,
    sell_fee: float,
    sell_tax: float,
) -> list[str]:
    specs = build_profile_snapshot_specs(args.repo_root, profile, dataset=DATASET)
    cmd = [
        "uv",
        "run",
        "--locked",
        "selective-prediction",
        "periodic-rebalance",
        "--base-prices",
        str(specs["base"]["prices"]),
        "--base-manifest",
        str(specs["base"]["manifest"]),
        "--base-member",
        str(specs["base"]["member"]),
        "--base-instrument",
        str(specs["base"]["instrument"]),
        "--leveraged-prices",
        str(specs["leveraged"]["prices"]),
        "--leveraged-manifest",
        str(specs["leveraged"]["manifest"]),
        "--leveraged-member",
        str(specs["leveraged"]["member"]),
        "--leveraged-instrument",
        str(specs["leveraged"]["instrument"]),
        "--allocations",
        "100/0",
        "75/25",
        "50/50",
        "25/75",
        "0/100",
        "--rebalance-frequencies",
        "none",
        "monthly",
        "quarterly",
        "semiannual",
        "annual",
        "--rebalance-timing",
        args.rebalance_timing,
        "--rebalance-tolerance",
        str(args.rebalance_tolerance),
        "--output",
        str(out_dir),
    ]
    cmd.extend(
        _common_cli_flags(
            args, profile, buy_fee=buy_fee, sell_fee=sell_fee, sell_tax=sell_tax
        )
    )
    return cmd


def _build_three_state_command(
    args: argparse.Namespace,
    profile: MarketProfile,
    out_dir: Path,
    *,
    buy_fee: float,
    sell_fee: float,
    sell_tax: float,
) -> list[str]:
    specs = build_profile_snapshot_specs(args.repo_root, profile, dataset=DATASET)
    cmd = [
        "uv",
        "run",
        "--locked",
        "selective-prediction",
        "regime-allocation",
        "--signal-prices",
        str(specs["signal"]["prices"]),
        "--signal-manifest",
        str(specs["signal"]["manifest"]),
        "--signal-member",
        str(specs["signal"]["member"]),
        "--signal-instrument",
        str(specs["signal"]["instrument"]),
        "--base-prices",
        str(specs["base"]["prices"]),
        "--base-manifest",
        str(specs["base"]["manifest"]),
        "--base-member",
        str(specs["base"]["member"]),
        "--base-instrument",
        str(specs["base"]["instrument"]),
        "--leveraged-prices",
        str(specs["leveraged"]["prices"]),
        "--leveraged-manifest",
        str(specs["leveraged"]["manifest"]),
        "--leveraged-member",
        str(specs["leveraged"]["member"]),
        "--leveraged-instrument",
        str(specs["leveraged"]["instrument"]),
        "--sma-windows",
        "10",
        "250",
        "--buffer-pct",
        "0.02",
        "--output",
        str(out_dir),
    ]
    cmd.extend(
        _common_cli_flags(
            args, profile, buy_fee=buy_fee, sell_fee=sell_fee, sell_tax=sell_tax
        )
    )
    return cmd


def _compute_actual_nominal_exposure_from_equity_csv(
    eq_csv: Path,
    *,
    leverage_multiple: float,
    period_start: str | None = None,
    period_end: str | None = None,
) -> float | None:
    if not eq_csv.is_file():
        return None
    exposures: list[float] = []
    with eq_csv.open("r", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            d_str = row.get("session") or row.get("date")
            if not d_str:
                continue
            if period_start is not None and d_str < period_start:
                continue
            if period_end is not None and d_str > period_end:
                continue
            w_base = float(row["base_actual_weight"])
            w_lev = float(row["leveraged_actual_weight"])
            exposures.append(w_base + leverage_multiple * w_lev)
    if not exposures:
        return None
    return sum(exposures) / len(exposures)


def _pair_nearest_static(
    gsa_row: dict[str, Any],
    static_rows: list[dict[str, Any]],
    *,
    key: str,
    tolerance: float,
) -> dict[str, Any]:
    val = gsa_row.get(key)
    if val is None or not static_rows:
        return {
            "matched_strategy": None,
            "matched_strategy_within_tolerance": None,
            "vt_value": val,
            "matched_value": None,
            "diff": None,
            "within_tolerance": False,
            "paired_within_tolerance": False,
        }
    candidates = [r for r in static_rows if r.get(key) is not None]
    if not candidates:
        return {
            "matched_strategy": None,
            "matched_strategy_within_tolerance": None,
            "vt_value": val,
            "matched_value": None,
            "diff": None,
            "within_tolerance": False,
            "paired_within_tolerance": False,
        }
    best = min(candidates, key=lambda r: abs(float(r[key]) - float(val)))
    diff = float(val) - float(best[key])
    in_tol = abs(diff) <= tolerance
    return {
        "matched_strategy": best["strategy"],
        "matched_strategy_within_tolerance": best["strategy"] if in_tol else None,
        "vt_value": float(val),
        "matched_value": float(best[key]),
        "diff": diff,
        "within_tolerance": in_tol,
        "paired_within_tolerance": in_tol,
        "vt_annualized_twr": gsa_row.get("annualized_twr"),
        "matched_annualized_twr": best.get("annualized_twr"),
        "vt_mdd": gsa_row.get("mdd"),
        "matched_mdd": best.get("mdd"),
    }


def _pareto_frontier(rows: list[dict[str, Any]]) -> list[str]:
    valid = [
        r
        for r in rows
        if r.get("annualized_twr") is not None and r.get("mdd") is not None
    ]
    frontier: list[str] = []
    for r in valid:
        twr_r = float(r["annualized_twr"])
        mdd_r = float(r["mdd"])
        dominated = any(
            float(o["annualized_twr"]) >= twr_r
            and float(o["mdd"]) >= mdd_r
            and (float(o["annualized_twr"]) > twr_r or float(o["mdd"]) > mdd_r)
            for o in valid
            if o["strategy"] != r["strategy"]
        )
        if not dominated:
            frontier.append(str(r["strategy"]))
    return frontier


def _run_voo_benchmark(
    args: argparse.Namespace,
    *,
    buy_fee: float,
    sell_fee: float,
    out_dir: Path,
) -> dict[str, dict[str, Any]]:
    from datetime import date

    root = args.repo_root
    voo_csv = (
        root
        / "datasets"
        / DATASET
        / "files"
        / "user-supplied-voo-20261208"
        / "etfs"
        / "VOO.csv"
    )
    voo_manifest = (
        root / "datasets" / DATASET / "snapshots" / "user-supplied-voo-20261208.yaml"
    )
    end_date = args.end if args.end is not None else date(2026, 12, 7)
    code = f"""
import json
from datetime import date, timedelta
from pathlib import Path
from selective_prediction.data import SnapshotDataInput
from selective_prediction.portfolio_contracts import CommonEvaluationWindow, PortfolioMarketData
from selective_prediction.portfolio_evaluation import PortfolioEvaluator
from selective_prediction.portfolio_strategy import CashFlowScheduleConfig, ExecutionConfig, MultiAssetBuyAndHoldStrategy

voo_csv = Path({str(voo_csv)!r})
voo_man = Path({str(voo_manifest)!r})
loader = SnapshotDataInput(voo_man, dataset_id={DATASET!r})
close_md = loader.load(voo_csv, instrument="VOO", price_field="Close", include_actions=True, price_unit="USD", adjustment_semantics="split_adjusted", require_split_actions=False, require_dividend_actions=True)
open_md = loader.load(voo_csv, instrument="VOO", price_field="Open", include_actions=False, price_unit="USD", adjustment_semantics="split_adjusted")
sim_start = date.fromisoformat({args.research_start.isoformat()!r}) if not {args.fixed_period!r} else date.fromisoformat({args.start.isoformat()!r})
end_d = date.fromisoformat({end_date.isoformat()!r})
cal = tuple(obs.session_date for obs in close_md.observations if sim_start <= obs.session_date <= end_d)
pmd = PortfolioMarketData(portfolio_id="voo-bh", assets={{"VOO": close_md}}, execution_prices={{"VOO": open_md}}, calendar=cal, calendar_id="observed-union", currency="USD", timezone="America/New_York", periods_per_year=252)
win = CommonEvaluationWindow(start=sim_start, end=end_d, training_cutoffs={{"VOO": sim_start - timedelta(days=1)}})
exec_cfg = ExecutionConfig(fee_bps={buy_fee}, buy_fee_bps={buy_fee}, sell_fee_bps={sell_fee}, min_fee={args.min_fee}, sell_tax_bps=0.0, slippage_bps={args.slippage_bps}, dividend_mode={args.dividend_mode!r}, apply_splits=False)
cf_cfg = CashFlowScheduleConfig(contribution_amount={args.contribution_amount}, frequency="monthly", day_of_month={args.contribution_day}, non_trading_day_rule="next_trading_day") if {args.contribution_amount} > 0 else None
batch = MultiAssetBuyAndHoldStrategy(strategy_id="voo_buy_and_hold", initial_capital={args.initial_capital}, weights={{"VOO": 1.0}}, execution_config=exec_cfg, cash_flow_schedule=cf_cfg).run(pmd, win)
ev = PortfolioEvaluator()
periods = [("full", None, None)] if {args.fixed_period!r} else [("research", date.fromisoformat({args.research_start.isoformat()!r}), date.fromisoformat({args.research_end.isoformat()!r})), ("oos", date.fromisoformat({args.start.isoformat()!r}), end_d), ("full", date.fromisoformat({args.research_start.isoformat()!r}), end_d)]
out = {{}}
for pname, ps, pe in periods:
    m = {{item.name: item.value for item in ev.evaluate(batch, period_start=ps, period_end=pe).items}}
    p_snaps = [s for s in batch.snapshots if (ps is None or s.session_date >= ps) and (pe is None or s.session_date <= pe)]
    last_diag = p_snaps[-1].diagnostics if p_snaps else {{}}
    m["retained_dividend_cash_ratio"] = (
        float(last_diag.get("retained_dividend_cash", 0.0)) / p_snaps[-1].total_equity
        if p_snaps and p_snaps[-1].total_equity > 0
        else 0.0
    )
    m["mean_actual_nominal_exposure"] = (
        sum(s.positions["VOO"].actual_weight for s in p_snaps) / len(p_snaps)
        if p_snaps
        else None
    )
    out[pname] = m
print(json.dumps(out))
"""
    framework_dir = root / "frameworks" / "selective-prediction"
    proc = subprocess.run(
        ["uv", "run", "--locked", "python", "-c", code],
        cwd=framework_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "voo_metrics.json").write_text(proc.stdout, encoding="utf-8")
    return json.loads(proc.stdout)


def _parse_sma_pair(raw: str) -> tuple[int, int]:
    parts = raw.replace(":", "/").split("/")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(
            f"invalid SMA pair {raw!r}; expected FAST/SLOW"
        )
    fast, slow = int(parts[0]), int(parts[1])
    if fast < 1 or slow <= fast:
        raise argparse.ArgumentTypeError(
            f"require 1 <= fast < slow, got ({fast}, {slow})"
        )
    return (fast, slow)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse and validate CLI arguments for gradual_sma_study."""
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_study_arguments(
        parser,
        default_root=default_repo_root(Path(__file__)),
        dividend_choices=("none", "cash", "reinvest"),
    )
    parser.add_argument(
        "--profile",
        choices=("all", *PROFILES),
        default="all",
        help="Target market profile or 'all' (180 gradual + discrete combinations)",
    )
    parser.add_argument(
        "--sma-pairs",
        type=_parse_sma_pair,
        nargs="+",
        default=list(DEFAULT_SMA_PAIRS),
    )
    parser.add_argument(
        "--bandwidths",
        type=float,
        nargs="+",
        default=list(DEFAULT_BANDWIDTHS),
    )
    parser.add_argument(
        "--policy-modes",
        nargs="+",
        choices=DEFAULT_POLICY_MODES,
        default=list(DEFAULT_POLICY_MODES),
    )
    parser.add_argument(
        "--rebalance-frequencies",
        nargs="+",
        choices=DEFAULT_GSA_FREQUENCIES,
        default=list(DEFAULT_GSA_FREQUENCIES),
    )
    parser.add_argument(
        "--rebalance-timing",
        choices=("auto", "period_end_close", "causal_period_boundary"),
        default="auto",
    )
    parser.add_argument("--rebalance-tolerance", type=float, default=0.0)
    # Needed by shared _build_vt_command when VT controls are included
    parser.add_argument(
        "--target-volatilities", type=float, nargs="+", default=[0.10, 0.15, 0.20]
    )
    parser.add_argument(
        "--lookback-windows", type=int, nargs="+", default=[20, 60, 120]
    )
    parser.add_argument("--skip-static-controls", action="store_true")
    parser.add_argument("--skip-us-cost-sensitivity", action="store_true")
    parser.add_argument("--skip-three-state", action="store_true")
    parser.add_argument("--skip-vt", action="store_true")
    parser.add_argument("--skip-voo", action="store_true")
    args = parser.parse_args(argv)
    validate_common_study_args(parser, args)

    if args.profile == "all" and args.calendar is not None:
        parser.error(
            "--calendar applies to a single profile; use --exploratory-union with --profile all"
        )
    if not math.isfinite(args.rebalance_tolerance) or args.rebalance_tolerance < 0.0:
        parser.error("--rebalance-tolerance must be finite and nonnegative")
    for bw in args.bandwidths:
        if not math.isfinite(bw) or bw <= 0.0:
            parser.error("--bandwidths must be finite and positive")

    args.sma_pairs = tuple(dict.fromkeys(args.sma_pairs))
    args.bandwidths = tuple(dict.fromkeys(float(b) for b in args.bandwidths))
    args.policy_modes = tuple(dict.fromkeys(args.policy_modes))
    args.rebalance_frequencies = tuple(dict.fromkeys(args.rebalance_frequencies))

    selected_profiles = tuple(PROFILES) if args.profile == "all" else (args.profile,)
    for prof_name in selected_profiles:
        prof = PROFILES[prof_name]
        prof_end = args.end if args.end is not None else prof.coverage_end
        validate_profile_dates(
            parser,
            prof_name,
            prof,
            fixed_period=args.fixed_period,
            research_start=args.research_start,
            research_end=args.research_end,
            start=args.start,
            end=prof_end,
        )
    return args


def _gsa_combinations(
    sma_pairs: tuple[tuple[int, int], ...],
    bandwidths: tuple[float, ...],
    policy_modes: tuple[str, ...],
    rebalance_frequencies: tuple[str, ...],
) -> list[dict[str, Any]]:
    combos: list[dict[str, Any]] = []
    for fast_w, slow_w in sma_pairs:
        for bw in bandwidths:
            bw_pct = round(bw * 100)
            for pol in policy_modes:
                prefix = "gsa" if pol == "gradual" else "disc"
                for freq in rebalance_frequencies:
                    combos.append(
                        {
                            "strategy": f"{prefix}_{fast_w}_{slow_w}_b{bw_pct}_{freq}",
                            "fast_window": fast_w,
                            "slow_window": slow_w,
                            "bandwidth": bw,
                            "policy_mode": pol,
                            "rebalance_frequency": freq,
                        }
                    )
    return combos


def _build_gsa_command(
    args: argparse.Namespace,
    profile_name: str,
    profile: MarketProfile,
    out_dir: Path,
    *,
    buy_fee: float,
    sell_fee: float,
    sell_tax: float,
) -> list[str]:
    root = args.repo_root
    specs = build_profile_snapshot_specs(root, profile, dataset=DATASET)
    cmd = [
        "uv",
        "run",
        "--locked",
        "selective-prediction",
        "gradual-sma",
        "--signal-prices",
        str(specs["signal"]["prices"]),
        "--signal-manifest",
        str(specs["signal"]["manifest"]),
        "--signal-member",
        str(specs["signal"]["member"]),
        "--signal-instrument",
        str(specs["signal"]["instrument"]),
        "--base-prices",
        str(specs["base"]["prices"]),
        "--base-manifest",
        str(specs["base"]["manifest"]),
        "--base-member",
        str(specs["base"]["member"]),
        "--base-instrument",
        str(specs["base"]["instrument"]),
        "--leveraged-prices",
        str(specs["leveraged"]["prices"]),
        "--leveraged-manifest",
        str(specs["leveraged"]["manifest"]),
        "--leveraged-member",
        str(specs["leveraged"]["member"]),
        "--leveraged-instrument",
        str(specs["leveraged"]["instrument"]),
        "--leverage-multiple",
        str(LEVERAGE_MULTIPLES[profile_name]),
        "--gsa-sma-pairs",
        *[f"{f}/{s}" for f, s in args.sma_pairs],
        "--gsa-bandwidths",
        *[str(b) for b in args.bandwidths],
        "--gsa-policies",
        *args.policy_modes,
        "--gsa-frequencies",
        *args.rebalance_frequencies,
        "--rebalance-timing",
        args.rebalance_timing,
        "--rebalance-tolerance",
        str(args.rebalance_tolerance),
        "--output",
        str(out_dir),
    ]
    cmd.extend(
        _common_cli_flags(
            args, profile, buy_fee=buy_fee, sell_fee=sell_fee, sell_tax=sell_tax
        )
    )
    return cmd


def main(argv: list[str] | None = None) -> int:
    """Execute gradual SMA allocation study across selected MarketProfiles."""
    args = parse_args(argv)
    framework_dir = args.repo_root / "frameworks" / "selective-prediction"
    study_root = args.repo_root / "outputs" / "local" / ASSET / args.execution_id

    selected_profiles = tuple(PROFILES) if args.profile == "all" else (args.profile,)
    run_specs: list[dict[str, Any]] = []
    for prof_name in selected_profiles:
        prof = PROFILES[prof_name]
        buy_fee = args.buy_fee_bps if args.buy_fee_bps is not None else prof.fee_bps
        sell_fee = args.sell_fee_bps if args.sell_fee_bps is not None else prof.fee_bps
        sell_tax = (
            args.sell_tax_bps if args.sell_tax_bps is not None else prof.sell_tax_bps
        )
        run_specs.append(
            {
                "profile_name": prof_name,
                "profile": prof,
                "cost_scenario": "primary",
                "buy_fee": buy_fee,
                "sell_fee": sell_fee,
                "sell_tax": sell_tax,
            }
        )
        if not args.skip_us_cost_sensitivity and prof_name in ("spy_2x", "spy_3x"):
            run_specs.append(
                {
                    "profile_name": prof_name,
                    "profile": prof,
                    "cost_scenario": "us_10bps",
                    "buy_fee": 10.0,
                    "sell_fee": 10.0,
                    "sell_tax": 0.0,
                }
            )

    if args.dry_run:
        commands = []
        for spec in run_specs:
            base_out = study_root / spec["cost_scenario"] / spec["profile_name"]
            commands.append(
                shlex.join(
                    _build_gsa_command(
                        args,
                        spec["profile_name"],
                        spec["profile"],
                        base_out / "gsa",
                        buy_fee=spec["buy_fee"],
                        sell_fee=spec["sell_fee"],
                        sell_tax=spec["sell_tax"],
                    )
                )
            )
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "execution_id": args.execution_id,
                    "run_count": len(run_specs),
                    "commands": commands,
                },
                indent=2,
            )
        )
        return 0

    if study_root.exists():
        raise FileExistsError(f"Output directory already exists: {study_root}")
    study_root.mkdir(parents=True, exist_ok=False)

    all_metric_rows: list[dict[str, Any]] = []
    voo_results: dict[str, dict[str, dict[str, Any]]] = {}

    if not args.skip_voo and any(p in ("spy_2x", "spy_3x") for p in selected_profiles):
        voo_results["primary"] = _run_voo_benchmark(
            args,
            buy_fee=0.0,
            sell_fee=0.0,
            out_dir=study_root / "primary" / "voo",
        )
        if not args.skip_us_cost_sensitivity:
            voo_results["us_10bps"] = _run_voo_benchmark(
                args,
                buy_fee=10.0,
                sell_fee=10.0,
                out_dir=study_root / "us_10bps" / "voo",
            )

    for cost_scen, voo_periods in voo_results.items():
        for pname, m in voo_periods.items():
            all_metric_rows.append(
                {
                    "profile": "us_voo",
                    "cost_scenario": cost_scen,
                    "strategy": "voo_buy_and_hold",
                    "kind": "voo_benchmark",
                    "period": pname,
                    **m,
                }
            )

    pairing_diagnostics: dict[str, Any] = {}
    for spec in run_specs:
        prof_name = spec["profile_name"]
        prof = spec["profile"]
        cost_scen = spec["cost_scenario"]
        base_out = study_root / cost_scen / prof_name

        # 1. Gradual & Discrete SMA (36 combos per profile/cost_scenario)
        gsa_out = base_out / "gsa"
        gsa_cmd = _build_gsa_command(
            args,
            prof_name,
            prof,
            gsa_out,
            buy_fee=spec["buy_fee"],
            sell_fee=spec["sell_fee"],
            sell_tax=spec["sell_tax"],
        )
        subprocess.run(gsa_cmd, cwd=framework_dir, check=True)
        with (gsa_out / "metrics.csv").open("r", encoding="utf-8") as f:
            gsa_rows = list(csv.DictReader(f))
        for r in gsa_rows:
            parsed: dict[str, Any] = {
                "profile": prof_name,
                "cost_scenario": cost_scen,
            }
            for k, v in r.items():
                if k in (
                    "strategy",
                    "period",
                    "kind",
                    "policy_mode",
                    "rebalance_frequency",
                ):
                    parsed[k] = v
                elif v == "" or v is None:
                    parsed[k] = None
                else:
                    try:
                        parsed[k] = float(v)
                    except ValueError:
                        parsed[k] = v
            all_metric_rows.append(parsed)

        # 2. Static controls (17 per profile)
        static_rows_parsed: list[dict[str, Any]] = []
        if not args.skip_static_controls:
            st_out = base_out / "static"
            st_cmd = _build_static_command(
                args,
                prof,
                st_out,
                buy_fee=spec["buy_fee"],
                sell_fee=spec["sell_fee"],
                sell_tax=spec["sell_tax"],
            )
            subprocess.run(st_cmd, cwd=framework_dir, check=True)
            st_run = json.loads(
                (st_out / "comparison.json").read_text(encoding="utf-8")
            )
            k_mult = LEVERAGE_MULTIPLES[prof_name]
            for pname, pdata in st_run.get("periods", {}).items():
                p_win = pdata.get("window") or {}
                p_s = p_win.get("start")
                p_e = p_win.get("end")
                for st_name, m_st in pdata.get("metrics", {}).items():
                    if st_name == "base_buy_and_hold":
                        alloc_lbl = "100/0"
                    elif st_name == "leveraged_buy_and_hold":
                        alloc_lbl = "0/100"
                    else:
                        parts = st_name.split("_")
                        alloc_lbl = f"{int(parts[1])}/{int(parts[2])}"
                    actual_nom = _compute_actual_nominal_exposure_from_equity_csv(
                        st_out / f"{st_name}_equity.csv",
                        leverage_multiple=k_mult,
                        period_start=p_s,
                        period_end=p_e,
                    )
                    parsed_st: dict[str, Any] = {
                        "profile": prof_name,
                        "cost_scenario": cost_scen,
                        "strategy": st_name,
                        "kind": "static_control",
                        "period": pname,
                        "allocation": alloc_lbl,
                        "mean_actual_nominal_exposure": actual_nom,
                        **m_st,
                    }
                    static_rows_parsed.append(parsed_st)
                    all_metric_rows.append(parsed_st)

        # 3. Three-state reference
        if not args.skip_three_state:
            ts_out = base_out / "three_state"
            ts_cmd = _build_three_state_command(
                args,
                prof,
                ts_out,
                buy_fee=spec["buy_fee"],
                sell_fee=spec["sell_fee"],
                sell_tax=spec["sell_tax"],
            )
            subprocess.run(ts_cmd, cwd=framework_dir, check=True)
            ts_run = json.loads(
                (ts_out / "comparison.json").read_text(encoding="utf-8")
            )
            k_mult = LEVERAGE_MULTIPLES[prof_name]
            for pname, pdata in ts_run.get("periods", {}).items():
                m_ts = pdata.get("metrics", {}).get("three_state_regime", {})
                if m_ts:
                    p_win = pdata.get("window") or {}
                    ts_actual_nom = _compute_actual_nominal_exposure_from_equity_csv(
                        ts_out / "three_state_regime_equity.csv",
                        leverage_multiple=k_mult,
                        period_start=p_win.get("start"),
                        period_end=p_win.get("end"),
                    )
                    all_metric_rows.append(
                        {
                            "profile": prof_name,
                            "cost_scenario": cost_scen,
                            "strategy": "three_state_regime",
                            "kind": "three_state_reference",
                            "period": pname,
                            "mean_actual_nominal_exposure": ts_actual_nom,
                            **m_ts,
                        }
                    )

        # 4. Volatility Targeting reference (18 per profile, weekly/monthly)
        if not args.skip_vt:
            vt_out = base_out / "vt"
            vt_args = argparse.Namespace(**vars(args))
            vt_args.rebalance_frequencies = ("weekly", "monthly")
            vt_cmd = _build_vt_command(
                vt_args,
                prof_name,
                prof,
                vt_out,
                buy_fee=spec["buy_fee"],
                sell_fee=spec["sell_fee"],
                sell_tax=spec["sell_tax"],
            )
            subprocess.run(vt_cmd, cwd=framework_dir, check=True)
            with (vt_out / "metrics.csv").open("r", encoding="utf-8") as f:
                vt_rows = list(csv.DictReader(f))
            for r in vt_rows:
                if r.get("kind") != "volatility_targeting":
                    continue
                parsed_vt: dict[str, Any] = {
                    "profile": prof_name,
                    "cost_scenario": cost_scen,
                }
                for k, v in r.items():
                    if k in ("strategy", "period", "kind", "rebalance_frequency"):
                        parsed_vt[k] = v
                    elif v == "" or v is None:
                        parsed_vt[k] = None
                    else:
                        try:
                            parsed_vt[k] = float(v)
                        except ValueError:
                            parsed_vt[k] = v
                parsed_vt["kind"] = "vt_reference"
                all_metric_rows.append(parsed_vt)

        # 5. Post-hoc pairing diagnostics (full period)
        gsa_full = [
            r
            for r in all_metric_rows
            if r.get("profile") == prof_name
            and r.get("cost_scenario") == cost_scen
            and r.get("kind") == "sma_gradual"
            and r.get("period") == "full"
        ]
        st_full = [r for r in static_rows_parsed if r.get("period") == "full"]
        pairing_diagnostics[f"{cost_scen}:{prof_name}"] = {
            "note": "Post-hoc diagnostic only; not a tradable ex-ante strategy.",
            "pareto_frontier_gsa_and_static": _pareto_frontier(gsa_full + st_full),
            "pairings": {
                str(r["strategy"]): {
                    "equal_exposure": _pair_nearest_static(
                        r, st_full, key="mean_actual_nominal_exposure", tolerance=0.10
                    ),
                    "equal_risk": _pair_nearest_static(
                        r, st_full, key="annualized_volatility", tolerance=0.015
                    ),
                }
                for r in gsa_full
            },
        }

    fieldnames = list(dict.fromkeys(k for row in all_metric_rows for k in row))
    metrics_path = study_root / "metrics.csv"
    with metrics_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in all_metric_rows:
            writer.writerow(row)

    # Index discrete rows for matched-signal gradual-vs-discrete comparison
    discrete_index: dict[
        tuple[str, str, str, int, int, float, str], dict[str, Any]
    ] = {}
    for row in all_metric_rows:
        if row.get("kind") == "sma_discrete":
            key = (
                str(row["profile"]),
                str(row["cost_scenario"]),
                str(row["period"]),
                int(row["fast_window"]),
                int(row["slow_window"]),
                float(row["bandwidth"]),
                str(row["rebalance_frequency"]),
            )
            discrete_index[key] = row

    comp_rows: list[dict[str, Any]] = []
    for row in all_metric_rows:
        if row.get("kind") not in ("sma_gradual", "sma_discrete"):
            continue
        prof_name = str(row["profile"])
        cost_scen = str(row["cost_scenario"])
        pname = str(row["period"])
        base_match = next(
            (
                b
                for b in all_metric_rows
                if b.get("profile") == prof_name
                and b.get("cost_scenario") == cost_scen
                and b.get("strategy") == "base_buy_and_hold"
                and b.get("period") == pname
            ),
            None,
        )
        voo_match = (
            voo_results.get(cost_scen, {}).get(pname)
            if prof_name in ("spy_2x", "spy_3x")
            else None
        )
        disc_match = (
            discrete_index.get(
                (
                    prof_name,
                    cost_scen,
                    pname,
                    int(row["fast_window"]),
                    int(row["slow_window"]),
                    float(row["bandwidth"]),
                    str(row["rebalance_frequency"]),
                )
            )
            if row.get("kind") == "sma_gradual"
            else None
        )
        twr_v = row.get("annualized_twr")
        mdd_v = row.get("mdd")
        comp_entry: dict[str, Any] = {
            "profile": prof_name,
            "cost_scenario": cost_scen,
            "period": pname,
            "kind": row.get("kind"),
            "strategy": row["strategy"],
            "fast_window": row.get("fast_window"),
            "slow_window": row.get("slow_window"),
            "bandwidth": row.get("bandwidth"),
            "rebalance_frequency": row.get("rebalance_frequency"),
            "annualized_twr": twr_v,
            "mdd": mdd_v,
            "sharpe": row.get("sharpe"),
            "calmar": row.get("calmar"),
            "mean_actual_nominal_exposure": row.get("mean_actual_nominal_exposure"),
            "total_transaction_cost": row.get("total_transaction_cost"),
            "base_annualized_twr": base_match.get("annualized_twr")
            if base_match
            else None,
            "base_mdd": base_match.get("mdd") if base_match else None,
            "excess_twr_vs_base": (
                float(twr_v) - float(base_match["annualized_twr"])
                if twr_v is not None
                and base_match
                and base_match.get("annualized_twr") is not None
                else None
            ),
            "mdd_diff_vs_base": (
                float(mdd_v) - float(base_match["mdd"])
                if mdd_v is not None
                and base_match
                and base_match.get("mdd") is not None
                else None
            ),
            "excess_twr_vs_discrete": (
                float(twr_v) - float(disc_match["annualized_twr"])
                if twr_v is not None
                and disc_match
                and disc_match.get("annualized_twr") is not None
                else None
            ),
            "mdd_diff_vs_discrete": (
                float(mdd_v) - float(disc_match["mdd"])
                if mdd_v is not None
                and disc_match
                and disc_match.get("mdd") is not None
                else None
            ),
            "voo_annualized_twr": voo_match.get("annualized_twr")
            if voo_match
            else None,
            "voo_mdd": voo_match.get("mdd") if voo_match else None,
            "beats_voo_twr_and_mdd": (
                (
                    float(twr_v) > float(voo_match["annualized_twr"])
                    and abs(float(mdd_v)) <= abs(float(voo_match["mdd"]))
                )
                if twr_v is not None
                and mdd_v is not None
                and voo_match
                and voo_match.get("annualized_twr") is not None
                and voo_match.get("mdd") is not None
                else None
            ),
        }
        comp_rows.append(comp_entry)

    comp_path = study_root / "comparisons.csv"
    if comp_rows:
        with comp_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(comp_rows[0].keys()))
            writer.writeheader()
            for r in comp_rows:
                writer.writerow(r)

    pairing_path = study_root / "pairing_diagnostics.json"
    pairing_path.write_text(
        json.dumps(pairing_diagnostics, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )

    sp_version = None
    for spec in run_specs:
        gsa_run_file = (
            study_root
            / spec["cost_scenario"]
            / spec["profile_name"]
            / "gsa"
            / "run.json"
        )
        if gsa_run_file.is_file():
            sp_version = json.loads(gsa_run_file.read_text(encoding="utf-8")).get(
                "selective_prediction_version"
            )
            if sp_version:
                break

    summary = {
        "execution_id": args.execution_id,
        "command": list(sys.argv),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "selective_prediction_version": sp_version,
        "metrics_csv_sha256": hashlib.sha256(metrics_path.read_bytes()).hexdigest(),
        "comparisons_csv_sha256": (
            hashlib.sha256(comp_path.read_bytes()).hexdigest()
            if comp_path.is_file()
            else None
        ),
        "pairing_diagnostics_json_sha256": hashlib.sha256(
            pairing_path.read_bytes()
        ).hexdigest(),
        "row_count": len(all_metric_rows),
        "comparison_count": len(comp_rows),
        "output_dir": str(study_root),
    }
    (study_root / "summary.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
