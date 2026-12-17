"""Run fixed-allocation periodic rebalancing comparison study via the Framework.

Place in scripts/ and run from the quant-framework-1 repository root:
    uv run --locked python -m scripts.static_rebalancing_study --help

Evaluates up to 51 combinations across three MarketProfiles:
  - tw_2x (0050.TW / 00631L.TW, TWD, TWSE Snapshot, 14.25 bps fees + 10 bps sell tax)
  - spy_2x (SPY / SSO, USD, Yahoo Finance Snapshots, 0 bps cost assumption)
  - spy_3x (SPY / UPRO, USD, Yahoo Finance Snapshots, 0 bps cost assumption)

Per profile (17 combinations by default):
  - 5 Buy and Hold (`none`) baselines reusing PR #57 independent-sleeve semantics
    for 100/0, 75/25, 50/50, 25/75, and 0/100
  - 12 PeriodicRebalanceStrategy schedules for 75/25, 50/50, and 25/75 across
    monthly, quarterly, semiannual, and annual calendar periods

All simulation, cash-flow, corporate-action, and performance evaluation logic is
executed exclusively by the `selective-prediction` Framework (`periodic-rebalance`).
Results are written under outputs/local/static_rebalancing_study/<execution-id>/.
Runs with `--exploratory-union` are explicitly exploratory and do not certify
PIT availability, prior freeze, or complete exchange-calendar coverage.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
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

ASSET = "static_rebalancing_study"
DEFAULT_ALLOCATIONS = ("100/0", "75/25", "50/50", "25/75", "0/100")
DEFAULT_FREQUENCIES = ("none", "monthly", "quarterly", "semiannual", "annual")
METRIC_COLUMNS = (
    "final_equity",
    "total_invested_capital",
    "investment_pnl",
    "twr",
    "annualized_twr",
    "xirr",
    "mdd",
    "annualized_volatility",
    "sharpe",
    "calmar",
    "trade_count",
    "turnover",
    "total_transaction_cost",
    "starting_equity",
    "external_cash_flow",
)


def _validate_allocation_token(token: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d{1,3})/(\d{1,3})", token.strip())
    if not match:
        raise ValueError(
            f"invalid allocation {token!r}; expected BASE/LEVERAGED like 75/25"
        )
    base_pct, lev_pct = int(match.group(1)), int(match.group(2))
    if base_pct < 0 or lev_pct < 0 or base_pct + lev_pct != 100:
        raise ValueError(f"allocation {token!r} must be nonnegative and sum to 100")
    return base_pct, lev_pct


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse and validate CLI arguments for static_rebalancing_study."""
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
        help="Target market profile or 'all' (51 combinations)",
    )
    parser.add_argument(
        "--allocations",
        nargs="+",
        default=list(DEFAULT_ALLOCATIONS),
        help="Base/Leveraged allocation ratios summing to 100 (e.g. 100/0 75/25)",
    )
    parser.add_argument(
        "--rebalance-frequencies",
        nargs="+",
        choices=DEFAULT_FREQUENCIES,
        default=list(DEFAULT_FREQUENCIES),
        help="Rebalance frequencies to evaluate",
    )
    parser.add_argument(
        "--rebalance-timing",
        choices=("auto", "period_end_close", "causal_period_boundary"),
        default="auto",
    )
    parser.add_argument("--rebalance-tolerance", type=float, default=0.0)
    args = parser.parse_args(argv)
    validate_common_study_args(parser, args)

    if args.profile == "all" and args.calendar is not None:
        parser.error(
            "--calendar applies to a single profile; use --exploratory-union with --profile all"
        )
    if not math.isfinite(args.rebalance_tolerance) or args.rebalance_tolerance < 0.0:
        parser.error("--rebalance-tolerance must be finite and nonnegative")
    try:
        parsed_allocs = [_validate_allocation_token(tok) for tok in args.allocations]
    except ValueError as exc:
        parser.error(str(exc))
    args.parsed_allocations = tuple(dict.fromkeys(parsed_allocs))
    args.rebalance_frequencies = list(dict.fromkeys(args.rebalance_frequencies))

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


def _profile_combinations(
    allocations: tuple[tuple[int, int], ...],
    frequencies: list[str],
) -> list[dict[str, Any]]:
    combos: list[dict[str, Any]] = []
    for base_pct, lev_pct in allocations:
        label = f"{base_pct}/{lev_pct}"
        if base_pct in (0, 100):
            if "none" in frequencies:
                key = (
                    "base_buy_and_hold" if base_pct == 100 else "leveraged_buy_and_hold"
                )
                combos.append(
                    {
                        "strategy": key,
                        "allocation": label,
                        "base_weight": base_pct / 100.0,
                        "leveraged_weight": lev_pct / 100.0,
                        "rebalance_frequency": "none",
                    }
                )
            continue
        for freq in frequencies:
            key = (
                f"static_{base_pct}_{lev_pct}_buy_and_hold"
                if freq == "none"
                else f"static_{base_pct}_{lev_pct}_{freq}"
            )
            combos.append(
                {
                    "strategy": key,
                    "allocation": label,
                    "base_weight": base_pct / 100.0,
                    "leveraged_weight": lev_pct / 100.0,
                    "rebalance_frequency": freq,
                }
            )
    return combos


def _build_profile_command(
    args: argparse.Namespace,
    profile_name: str,
    profile: MarketProfile,
    profile_output: Path,
) -> list[str]:
    root = args.repo_root
    framework = root / "frameworks" / "selective-prediction"
    specs = build_profile_snapshot_specs(root, profile, dataset=DATASET)
    end_date = args.end if args.end is not None else profile.coverage_end
    buy_fee = args.buy_fee_bps if args.buy_fee_bps is not None else profile.fee_bps
    sell_fee = args.sell_fee_bps if args.sell_fee_bps is not None else profile.fee_bps
    sell_tax = (
        args.sell_tax_bps if args.sell_tax_bps is not None else profile.sell_tax_bps
    )

    cmd = [
        "uv",
        "run",
        "--project",
        str(framework),
        "--locked",
        "selective-prediction",
        "periodic-rebalance",
    ]
    for role in ("base", "leveraged"):
        spec = specs[role]
        cmd.extend(
            [
                f"--{role}-prices",
                str(spec["prices"]),
                f"--{role}-manifest",
                str(spec["manifest"]),
                f"--{role}-member",
                str(spec["member"]),
                f"--{role}-instrument",
                str(spec["instrument"]),
            ]
        )
    cmd.extend(
        [
            "--dataset-id",
            DATASET,
            "--start",
            args.start.isoformat(),
            "--end",
            end_date.isoformat(),
            "--output",
            str(profile_output),
            "--price-column",
            "Close",
            "--execution-price-column",
            "Open",
            "--allocations",
            *(f"{b}/{l}" for b, l in args.parsed_allocations),
            "--rebalance-frequencies",
            *args.rebalance_frequencies,
            "--rebalance-timing",
            args.rebalance_timing,
            "--rebalance-tolerance",
            str(args.rebalance_tolerance),
            "--initial-capital",
            str(args.initial_capital),
            "--contribution-amount",
            str(args.contribution_amount),
            "--contribution-day",
            str(args.contribution_day),
            "--non-trading-day-rule",
            "next_trading_day",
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
            "--currency",
            profile.currency,
            "--timezone",
            profile.timezone,
            "--risk-free-rate",
            "0",
            "--adjustment-semantics",
            profile.adjustment_semantics,
        ]
    )
    if profile.apply_splits:
        cmd.append("--apply-splits")
    if not args.fixed_period:
        cmd.extend(
            [
                "--research-start",
                args.research_start.isoformat(),
                "--research-end",
                args.research_end.isoformat(),
            ]
        )
    if args.calendar is not None:
        cmd.extend(
            [
                "--calendar",
                str(args.calendar),
                "--calendar-sha256",
                args.calendar_sha256,
            ]
        )
    else:
        cmd.extend(["--calendar-mode", "observed_union"])
    return cmd


def build_execution_plan(args: argparse.Namespace) -> list[dict[str, Any]]:
    """Build per-profile Framework execution commands and strategy combinations."""
    output_root = args.repo_root / "outputs" / "local" / ASSET / args.execution_id
    selected = tuple(PROFILES) if args.profile == "all" else (args.profile,)
    combos = _profile_combinations(args.parsed_allocations, args.rebalance_frequencies)
    plan: list[dict[str, Any]] = []
    for profile_name in selected:
        profile = PROFILES[profile_name]
        profile_dir = output_root / "profiles" / profile_name
        plan.append(
            {
                "profile": profile_name,
                "currency": profile.currency,
                "output_dir": profile_dir,
                "combinations": combos,
                "command": _build_profile_command(
                    args, profile_name, profile, profile_dir
                ),
            }
        )
    return plan


def _diff(left: float | None, right: float | None) -> float | None:
    if left is None or right is None:
        return None
    return float(left) - float(right)


def aggregate_outputs(
    output_root: Path, profile_dirs: list[tuple[str, Path]]
) -> dict[str, Any]:
    """Consolidate Framework metrics and baseline comparisons without recalculating them."""
    metric_rows: list[dict[str, Any]] = []
    comp_rows: list[dict[str, Any]] = []
    metric_keys: list[str] = []
    total_combinations = 0

    for profile_name, profile_dir in profile_dirs:
        doc = json.loads((profile_dir / "comparison.json").read_text(encoding="utf-8"))
        matrix = doc["matrix"]
        total_combinations += len(matrix)
        currency = PROFILES[profile_name].currency

        for period, block in doc["periods"].items():
            metrics_map = block["metrics"]
            vs_base = block.get("comparisons_vs_base", {})
            vs_same = block.get("comparisons_vs_same_allocation_none", {})
            base_m = metrics_map.get("base_buy_and_hold", {})
            window = block["window"]

            for strat_key, meta in matrix.items():
                vals = metrics_map[strat_key]
                for k in vals:
                    if k not in metric_keys:
                        metric_keys.append(k)
                metric_rows.append(
                    {
                        "profile": profile_name,
                        "currency": currency,
                        "period": period,
                        "window_start": window["start"],
                        "window_end": window["end"],
                        "strategy": strat_key,
                        "allocation": meta["allocation"],
                        "base_weight": meta["base_weight"],
                        "leveraged_weight": meta["leveraged_weight"],
                        "rebalance_frequency": meta["rebalance_frequency"],
                        "same_allocation_none": meta["same_allocation_none"],
                        **vals,
                    }
                )

                same_none_key = meta["same_allocation_none"]
                same_m = metrics_map.get(same_none_key, {})
                same_cmp = vs_same.get(strat_key, {})
                base_cmp = vs_base.get(strat_key, {})
                comp_rows.append(
                    {
                        "profile": profile_name,
                        "currency": currency,
                        "period": period,
                        "strategy": strat_key,
                        "allocation": meta["allocation"],
                        "rebalance_frequency": meta["rebalance_frequency"],
                        "same_allocation_none": same_none_key,
                        "excess_twr_vs_same_none": same_cmp.get("excess_twr"),
                        "excess_annualized_twr_vs_same_none": same_cmp.get(
                            "excess_annualized_twr"
                        ),
                        "delta_final_equity_vs_same_none": _diff(
                            vals.get("final_equity"), same_m.get("final_equity")
                        ),
                        "delta_xirr_vs_same_none": _diff(
                            vals.get("xirr"), same_m.get("xirr")
                        ),
                        "delta_mdd_vs_same_none": _diff(
                            vals.get("mdd"), same_m.get("mdd")
                        ),
                        "delta_sharpe_vs_same_none": _diff(
                            vals.get("sharpe"), same_m.get("sharpe")
                        ),
                        "delta_calmar_vs_same_none": _diff(
                            vals.get("calmar"), same_m.get("calmar")
                        ),
                        "delta_total_transaction_cost_vs_same_none": _diff(
                            vals.get("total_transaction_cost"),
                            same_m.get("total_transaction_cost"),
                        ),
                        "delta_trade_count_vs_same_none": _diff(
                            vals.get("trade_count"), same_m.get("trade_count")
                        ),
                        "delta_turnover_vs_same_none": _diff(
                            vals.get("turnover"), same_m.get("turnover")
                        ),
                        "excess_twr_vs_base": base_cmp.get("excess_twr"),
                        "excess_annualized_twr_vs_base": base_cmp.get(
                            "excess_annualized_twr"
                        ),
                        "delta_mdd_vs_base": _diff(vals.get("mdd"), base_m.get("mdd")),
                        "delta_sharpe_vs_base": _diff(
                            vals.get("sharpe"), base_m.get("sharpe")
                        ),
                        "delta_calmar_vs_base": _diff(
                            vals.get("calmar"), base_m.get("calmar")
                        ),
                    }
                )

    if not metric_rows:
        raise ValueError("No Framework metrics returned")

    metric_fields = [
        "profile",
        "currency",
        "period",
        "window_start",
        "window_end",
        "strategy",
        "allocation",
        "base_weight",
        "leveraged_weight",
        "rebalance_frequency",
        "same_allocation_none",
        *metric_keys,
    ]
    with (output_root / "metrics.csv").open(
        "x", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=metric_fields)
        writer.writeheader()
        writer.writerows(metric_rows)

    comp_fields = list(comp_rows[0].keys())
    with (output_root / "comparisons.csv").open(
        "x", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=comp_fields)
        writer.writeheader()
        writer.writerows(comp_rows)

    summary = {
        "total_profiles": len(profile_dirs),
        "total_combinations": total_combinations,
        "metric_rows": len(metric_rows),
        "comparison_rows": len(comp_rows),
        "metrics_csv": str(output_root / "metrics.csv"),
        "comparisons_csv": str(output_root / "comparisons.csv"),
    }
    with (output_root / "summary.json").open("x", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, allow_nan=False)
        handle.write("\n")
    return summary


def main(argv: list[str] | None = None) -> int:
    """Execute static allocation periodic rebalancing study across selected profiles."""
    args = parse_args(argv)
    plan = build_execution_plan(args)
    output_root = args.repo_root / "outputs" / "local" / ASSET / args.execution_id
    if args.dry_run:
        for item in plan:
            print(f"# {item['profile']} ({len(item['combinations'])} combinations)")
            print(shlex.join(item["command"]))
        return 0
    if args.exploratory_union:
        print(
            "EXPLORATION: observed union is not a complete market calendar.",
            file=sys.stderr,
        )
    try:
        if output_root.exists():
            raise FileExistsError(f"Output directory already exists: {output_root}")
        project = args.repo_root / "frameworks" / "selective-prediction"
        for required_path in (project / "pyproject.toml", project / "uv.lock"):
            if not required_path.is_file():
                raise FileNotFoundError(required_path)
        for item in plan:
            cmd = item["command"]
            for flag in (
                "--base-prices",
                "--base-manifest",
                "--leveraged-prices",
                "--leveraged-manifest",
            ):
                p = Path(cmd[cmd.index(flag) + 1])
                if not p.is_file():
                    raise FileNotFoundError(p)
        if args.calendar is not None:
            digest = hashlib.sha256(args.calendar.read_bytes()).hexdigest()
            if digest != args.calendar_sha256:
                raise ValueError("Calendar SHA-256 mismatch")

        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=args.repo_root, text=True
        ).strip()
        status = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=args.repo_root, text=True
        )
        (output_root / "profiles").mkdir(parents=True, exist_ok=False)

        profile_dirs: list[tuple[str, Path]] = []
        for item in plan:
            subprocess.run(item["command"], cwd=args.repo_root, check=True)
            profile_dirs.append((item["profile"], item["output_dir"]))

        summary = aggregate_outputs(output_root, profile_dirs)
        with (output_root / "script_run.json").open("x", encoding="utf-8") as handle:
            json.dump(
                {
                    "execution_id": args.execution_id,
                    "profile_selection": args.profile,
                    "profiles": [item["profile"] for item in plan],
                    "total_combinations": summary["total_combinations"],
                    "allocations": list(args.allocations),
                    "rebalance_frequencies": list(args.rebalance_frequencies),
                    "rebalance_timing": args.rebalance_timing,
                    "rebalance_tolerance": args.rebalance_tolerance,
                    "repository_commit": commit,
                    "worktree_clean_before_execution": not bool(status.strip()),
                    "script_sha256": hashlib.sha256(
                        Path(__file__).read_bytes()
                    ).hexdigest(),
                    "framework_commands": [item["command"] for item in plan],
                    "classification": "exploration",
                    "data_rights": "operator_confirmed_not_independently_verified",
                    "summary": summary,
                },
                handle,
                indent=2,
            )
            handle.write("\n")
        print(f"Results: {output_root}")
        return 0
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.CalledProcessError,
    ) as exc:
        print(
            f"Study failed: {exc}; any partial outputs are retained at {output_root}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
