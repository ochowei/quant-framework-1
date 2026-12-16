"""Shared market study profile definitions and validation helpers for research Scripts."""

from __future__ import annotations

import argparse
import math
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

DATASET = "market-data-daily"


@dataclass(frozen=True)
class MarketProfile:
    """Pinned profile metadata for base and leveraged ETF research studies."""

    base: str
    leveraged: str
    base_snapshot: str
    leveraged_snapshot: str
    currency: str
    timezone: str
    adjustment_semantics: str
    signal_split_mode: str
    apply_splits: bool
    coverage_start: date
    coverage_end: date
    fee_bps: float
    sell_tax_bps: float


PROFILES: dict[str, MarketProfile] = {
    "tw_2x": MarketProfile(
        "0050.TW",
        "00631L.TW",
        "twse-taiwan-etfs-20261215",
        "twse-taiwan-etfs-20261215",
        "TWD",
        "Asia/Taipei",
        "unadjusted_close",
        "raw_split_aware",
        True,
        date(2014, 10, 31),
        date(2026, 12, 15),
        14.25,
        10.0,
    ),
    "spy_2x": MarketProfile(
        "SPY",
        "SSO",
        "yahoo-finance-20261208",
        "yahoo-finance-leveraged-etfs-20261211",
        "USD",
        "America/New_York",
        "split_adjusted",
        "legacy",
        False,
        date(2006, 6, 21),
        date(2026, 12, 7),
        0.0,
        0.0,
    ),
    "spy_3x": MarketProfile(
        "SPY",
        "UPRO",
        "yahoo-finance-20261208",
        "yahoo-finance-leveraged-etfs-20261211",
        "USD",
        "America/New_York",
        "split_adjusted",
        "legacy",
        False,
        date(2009, 6, 25),
        date(2026, 12, 7),
        0.0,
        0.0,
    ),
}


def default_repo_root(script_path: Path) -> Path:
    """Resolve the repository root containing frameworks/selective-prediction."""
    candidate = script_path.resolve().parent.parent
    if (candidate / "frameworks" / "selective-prediction").is_dir():
        return candidate
    return Path.cwd()


def build_profile_snapshot_specs(
    repo_root: Path, profile: MarketProfile, *, dataset: str = DATASET
) -> dict[str, dict[str, object]]:
    """Build verified Snapshot CSV, manifest, and member paths for a MarketProfile."""
    dataset_dir = repo_root / "datasets" / dataset
    specs: dict[str, dict[str, object]] = {}
    for role, instrument, snapshot in (
        ("signal", profile.base, profile.base_snapshot),
        ("base", profile.base, profile.base_snapshot),
        ("leveraged", profile.leveraged, profile.leveraged_snapshot),
    ):
        member = f"etfs/{instrument}.csv"
        specs[role] = {
            "instrument": instrument,
            "snapshot": snapshot,
            "manifest": dataset_dir / "snapshots" / f"{snapshot}.yaml",
            "prices": dataset_dir / "files" / snapshot / member,
            "member": member,
        }
    return specs


def add_common_study_arguments(
    parser: argparse.ArgumentParser,
    *,
    default_root: Path,
    dividend_choices: tuple[str, ...] = ("cash", "reinvest"),
) -> None:
    """Register shared date, calendar, cash-flow, cost, and execution-id flags."""
    parser.add_argument("--repo-root", type=Path, default=default_root)
    calendar = parser.add_mutually_exclusive_group(required=True)
    calendar.add_argument("--calendar", type=Path, help="Fixed external calendar JSON")
    calendar.add_argument("--exploratory-union", action="store_true")
    parser.add_argument("--calendar-sha256")
    parser.add_argument(
        "--data-rights-confirmed",
        action="store_true",
        help="Confirm applicable private execution rights; not a license grant",
    )
    parser.add_argument(
        "--fixed-period",
        action="store_true",
        help="Use one fixed window instead of Research/OOS segments",
    )
    parser.add_argument(
        "--research-start", type=date.fromisoformat, default=date(2015, 1, 5)
    )
    parser.add_argument(
        "--research-end", type=date.fromisoformat, default=date(2026, 4, 9)
    )
    parser.add_argument(
        "--start",
        type=date.fromisoformat,
        help="OOS start, or full-window start in --fixed-period mode",
    )
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--initial-capital", type=float, default=100000.0)
    parser.add_argument("--contribution-amount", type=float, default=10000.0)
    parser.add_argument("--contribution-day", type=int, default=1)
    parser.add_argument("--buy-fee-bps", type=float)
    parser.add_argument("--sell-fee-bps", type=float)
    parser.add_argument("--sell-tax-bps", type=float)
    parser.add_argument("--min-fee", type=float, default=0.0)
    parser.add_argument("--slippage-bps", type=float, default=0.0)
    parser.add_argument("--dividend-mode", choices=dividend_choices, default="cash")
    parser.add_argument("--execution-id", default=None)
    parser.add_argument("--dry-run", action="store_true", help="Print command only")


def validate_common_study_args(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> None:
    """Validate common calendar, rights, window, cash-flow, cost, and execution-id args."""
    args.repo_root = args.repo_root.expanduser().resolve()
    if args.calendar is not None:
        args.calendar = args.calendar.expanduser().resolve()
        if not args.calendar_sha256 or not re.fullmatch(
            r"[0-9a-fA-F]{64}", args.calendar_sha256
        ):
            parser.error("--calendar requires --calendar-sha256 with 64 hex digits")
        args.calendar_sha256 = args.calendar_sha256.lower()
    elif args.calendar_sha256 is not None:
        parser.error("--calendar-sha256 requires --calendar")
    if not args.dry_run and not args.data_rights_confirmed:
        parser.error(
            "Confirm applicable data-use rights before execution; see --data-rights-confirmed"
        )
    if args.start is None:
        args.start = args.research_start if args.fixed_period else date(2026, 4, 10)
    for key in ("initial_capital", "contribution_amount", "min_fee", "slippage_bps"):
        value = getattr(args, key)
        if not math.isfinite(value) or value < 0:
            parser.error(f"{key} must be finite and nonnegative")
    if args.initial_capital <= 0:
        parser.error("initial-capital must be positive")
    for fee_key in ("buy_fee_bps", "sell_fee_bps", "sell_tax_bps"):
        val = getattr(args, fee_key)
        if val is not None and (not math.isfinite(val) or val < 0):
            parser.error(f"{fee_key} must be finite and nonnegative")
    if not 1 <= args.contribution_day <= 28:
        parser.error(
            "contribution-day must be 1..28 for an unambiguous monthly schedule"
        )
    if args.execution_id is None:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        args.execution_id = f"{stamp}-{uuid4().hex[:12]}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", args.execution_id):
        parser.error("execution-id must be a safe single path component")


def validate_profile_dates(
    parser: argparse.ArgumentParser,
    profile_name: str,
    profile: MarketProfile,
    *,
    fixed_period: bool,
    research_start: date,
    research_end: date,
    start: date,
    end: date,
) -> None:
    """Check window ordering and US common-coverage bounds for a MarketProfile."""
    if start > end:
        parser.error("start must not follow end")
    if not fixed_period and not research_start <= research_end < start:
        parser.error("require research-start <= research-end < OOS start")
    if profile_name != "tw_2x":
        first = start if fixed_period else research_start
        if first < profile.coverage_start or end > profile.coverage_end:
            parser.error(
                f"dates outside {profile_name} common coverage: "
                f"{profile.coverage_start} to {profile.coverage_end}"
            )
