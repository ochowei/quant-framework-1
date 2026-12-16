"""Run fixed-parameter Taiwan or US three-state allocation via the Framework.

Place in scripts/ and run from the quant-framework-1 repository root:
    uv run --locked python scripts/three_state_regime_reproduction.py --help

A separately sourced, SHA-256-pinned calendar is preferred. For exploratory
runs only, explicitly select --exploratory-union. Actual execution requires
confirmation of applicable data-use rights. No data is downloaded or published.

Profiles: tw_2x (0050/00631L, TWSE Snapshot), spy_2x (SPY/SSO),
spy_3x (SPY/UPRO). US inputs use the pinned Yahoo Finance base and leveraged
Snapshots separately. All use Close signals, next-tradable-session Open fills,
and cash dividends. Taiwan uses raw prices and split accounting; US OHLC is
already split-adjusted and must not be adjusted again. Amounts are in the
profile currency (no FX conversion). US fees/tax default to zero as a modeling
assumption, not a claim of actual broker or tax costs. Override fees as needed.
All profiles default to a 2015-01-05 start, with the US end capped at the
common coverage date 2026-12-07. Use --research-start/--research-end/--start/
--end to select dates; --fixed-period uses only start/end.
Compare five static funding allocations (100/0, 75/25, 50/50, 25/75, 0/100)
and three-state rotation. Initial funding and each contribution are allocated
to independent Buy and Hold sleeves; no rebalancing or cash transfer.
Results remain under outputs/local/three_state_regime_reproduction/<execution-id>/.
Defaults are provisional reconstruction assumptions, not verified original article terms.
The Framework labels its run as exploration; this wrapper does not certify PIT,
prior freeze, historical-calendar completeness, or formal reproduction.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import shlex
import subprocess
import sys
from pathlib import Path

from libs.market_study_profiles import (
    DATASET,
    PROFILES,
    add_common_study_arguments,
    build_profile_snapshot_specs,
    default_repo_root,
    validate_common_study_args,
    validate_profile_dates,
)

ASSET = "three_state_regime_reproduction"
STRATEGIES = ("base_buy_and_hold", "leveraged_buy_and_hold", "three_state_regime")
STATIC_STRATEGIES = tuple(
    f"static_{100 - pct}_{pct}_buy_and_hold" for pct in (25, 50, 75)
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_study_arguments(
        parser,
        default_root=default_repo_root(Path(__file__)),
        dividend_choices=("cash", "reinvest"),
    )
    parser.add_argument("--profile", choices=PROFILES, default="tw_2x")
    parser.add_argument("--sma-windows", type=int, nargs=2, default=[10, 250])
    parser.add_argument("--buffer-pct", type=float, default=0.02)
    args = parser.parse_args(argv)
    profile = PROFILES[args.profile]
    if args.end is None:
        args.end = profile.coverage_end
    if args.buy_fee_bps is None:
        args.buy_fee_bps = profile.fee_bps
    if args.sell_fee_bps is None:
        args.sell_fee_bps = profile.fee_bps
    if args.sell_tax_bps is None:
        args.sell_tax_bps = profile.sell_tax_bps
    validate_common_study_args(parser, args)
    validate_profile_dates(
        parser,
        args.profile,
        profile,
        fixed_period=args.fixed_period,
        research_start=args.research_start,
        research_end=args.research_end,
        start=args.start,
        end=args.end,
    )
    if not 0 < args.sma_windows[0] < args.sma_windows[1]:
        parser.error("require 0 < short SMA < long SMA")
    if not math.isfinite(args.buffer_pct) or not 0 <= args.buffer_pct < 1:
        parser.error("buffer-pct must be in [0, 1)")
    return args


def build_command(args: argparse.Namespace) -> tuple[list[str], Path]:
    root = args.repo_root
    framework = root / "frameworks" / "selective-prediction"
    profile = PROFILES[args.profile]
    output = root / "outputs" / "local" / ASSET / args.execution_id
    cmd = [
        "uv",
        "run",
        "--project",
        str(framework),
        "--locked",
        "selective-prediction",
        "regime-allocation",
        "--include-static-allocations",
    ]
    specs = build_profile_snapshot_specs(root, profile, dataset=DATASET)
    for role in ("signal", "base", "leveraged"):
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
            args.end.isoformat(),
            "--output",
            str(output),
            "--price-column",
            "Close",
            "--execution-price-column",
            "Open",
            "--sma-windows",
            *map(str, args.sma_windows),
            "--buffer-pct",
            str(args.buffer_pct),
            "--regime-weights-json",
            json.dumps(
                {
                    "warmup": {},
                    "all_above": {profile.leveraged: 1.0},
                    "partial_above": {profile.base: 1.0},
                    "all_below": {},
                },
                separators=(",", ":"),
            ),
            "--initial-capital",
            str(args.initial_capital),
            "--contribution-amount",
            str(args.contribution_amount),
            "--contribution-day",
            str(args.contribution_day),
            "--non-trading-day-rule",
            "next_trading_day",
            "--buy-fee-bps",
            str(args.buy_fee_bps),
            "--sell-fee-bps",
            str(args.sell_fee_bps),
            "--sell-tax-bps",
            str(args.sell_tax_bps),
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
            "--signal-split-mode",
            profile.signal_split_mode,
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
    return cmd, output


def write_metrics(output: Path, *, require_static: bool = False) -> None:
    """Flatten Framework metrics; do not recompute financial statistics."""
    document = json.loads((output / "comparison.json").read_text(encoding="utf-8"))
    static = document.get("static_allocations", {})
    if static or require_static:
        if set(static) != set(STATIC_STRATEGIES):
            raise ValueError("Missing or unexpected static allocation baselines")
        strategies = (STRATEGIES[0], *STATIC_STRATEGIES, *STRATEGIES[1:])
    else:
        strategies = STRATEGIES
    rows = []
    columns = ["period", "strategy"]
    for period, block in document["periods"].items():
        if set(block["metrics"]) != set(strategies):
            raise ValueError("Unexpected Framework strategy metrics")
        for strategy in strategies:
            values = block["metrics"][strategy]
            if not isinstance(values, dict) or {"period", "strategy"} & values.keys():
                raise ValueError("Unexpected Framework metrics schema")
            rows.append({"period": period, "strategy": strategy, **values})
            for key in values:
                if key not in columns:
                    columns.append(key)
    if not rows:
        raise ValueError("No Framework metrics returned")
    with (output / "metrics.csv").open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    cmd, output = build_command(args)
    if args.dry_run:
        print(shlex.join(cmd))
        return 0
    if args.exploratory_union:
        print(
            "EXPLORATION: observed union is not a complete market calendar.",
            file=sys.stderr,
        )
    try:
        if output.exists():
            raise FileExistsError(f"Output directory already exists: {output}")
        project = args.repo_root / "frameworks" / "selective-prediction"
        required = [project / "pyproject.toml", project / "uv.lock"]
        for flag in (
            "--signal-prices",
            "--signal-manifest",
            "--base-prices",
            "--base-manifest",
            "--leveraged-prices",
            "--leveraged-manifest",
        ):
            required.append(Path(cmd[cmd.index(flag) + 1]))
        for path in required:
            if not path.is_file():
                raise FileNotFoundError(path)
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
        subprocess.run(cmd, cwd=args.repo_root, check=True)
        write_metrics(output, require_static=True)
        # Additional wrapper provenance; preserve the Framework's run.json unchanged.
        with (output / "script_run.json").open("x", encoding="utf-8") as handle:
            json.dump(
                {
                    "execution_id": args.execution_id,
                    "profile": args.profile,
                    "currency": PROFILES[args.profile].currency,
                    "repository_commit": commit,
                    "worktree_clean_before_execution": not bool(status.strip()),
                    "script_sha256": hashlib.sha256(
                        Path(__file__).read_bytes()
                    ).hexdigest(),
                    "framework_command": cmd,
                    "classification": "exploration",
                    "data_rights": "operator_confirmed_not_independently_verified",
                },
                handle,
                indent=2,
            )
            handle.write("\n")
        print(f"Results: {output}")
        return 0
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.CalledProcessError,
    ) as exc:
        print(
            f"Study failed: {exc}; any partial outputs are retained at {output}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
