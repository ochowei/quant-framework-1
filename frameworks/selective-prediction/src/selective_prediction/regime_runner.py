"""Reproducible runner for regime-based asset allocation vs Buy and Hold baselines (SP-058)."""

from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import json
import platform
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .baseline import _sessions
from .contracts import ContractValidationError, CorporateActionEvent, MarketData
from .data import SnapshotDataInput
from .portfolio_contracts import (
    CommonEvaluationWindow,
    PortfolioDecision,
    PortfolioMarketData,
    PortfolioResultBatch,
)
from .portfolio_evaluation import PortfolioEvaluator
from .portfolio_strategy import (
    CashFlowScheduleConfig,
    ExecutionConfig,
    MultiAssetBuyAndHoldStrategy,
    RegimeAllocationConfig,
    RegimeAllocationStrategy,
)
from .regime import RegimeDetectorConfig, SmaBandRule


def _parse_aware_iso_timestamp(value: str, field: str = "frozen_at") -> datetime:
    """Parse an ISO-8601 datetime string that MUST include a time and explicit timezone."""
    if not isinstance(value, str) or not value.strip():
        raise ContractValidationError(f"{field} must be a non-empty string")
    text = value.strip()
    if "T" not in text and "t" not in text and " " not in text:
        raise ContractValidationError(
            f"{field} must be a full ISO-8601 datetime with an explicit timezone"
        )
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ContractValidationError(
            f"{field} must be a valid ISO-8601 datetime with an explicit timezone"
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ContractValidationError(
            f"{field} must include an explicit timezone offset"
        )
    return parsed


@dataclass(frozen=True, slots=True)
class ParameterFreezeRecord:
    """Declared parameter freeze record for consistency checking prior to OOS evaluation."""

    freeze_id: str
    parameter_hash: str
    research_start: date
    research_end: date
    frozen_at: str
    freeze_source: str

    def __post_init__(self) -> None:
        for name in ("freeze_id", "frozen_at", "freeze_source"):
            val = getattr(self, name)
            if not isinstance(val, str) or not val.strip():
                raise ContractValidationError(f"{name} must be a non-empty string")
        if not isinstance(self.parameter_hash, str) or not re.fullmatch(
            r"[0-9a-fA-F]{64}", self.parameter_hash
        ):
            raise ContractValidationError(
                "parameter_hash must be a 64-character SHA-256 hex digest"
            )
        if isinstance(self.research_start, datetime) or not isinstance(
            self.research_start, date
        ):
            raise ContractValidationError("research_start must be a date")
        if isinstance(self.research_end, datetime) or not isinstance(
            self.research_end, date
        ):
            raise ContractValidationError("research_end must be a date")
        if self.research_start > self.research_end:
            raise ContractValidationError("research_start must not follow research_end")
        _parse_aware_iso_timestamp(self.frozen_at, "frozen_at")

    def parsed_frozen_at(self) -> datetime:
        """Return timezone-aware datetime parsed from frozen_at."""
        return _parse_aware_iso_timestamp(self.frozen_at, "frozen_at")


def _static_weights(base: str, leveraged: str) -> dict[str, dict[str, float]]:
    if base == leveraged:
        raise ContractValidationError("static allocations require distinct instruments")
    return {
        f"static_{100 - pct}_{pct}_buy_and_hold": {
            base: (100 - pct) / 100,
            leveraged: pct / 100,
        }
        for pct in (25, 50, 75)
    }


def compute_regime_parameter_hash(
    *,
    signal_instrument: str,
    base_instrument: str,
    leveraged_instrument: str,
    sma_windows: Sequence[int],
    buffer_pct: float,
    regime_weights: Mapping[str, Mapping[str, float]],
    initial_capital: float,
    contribution_amount: float,
    contribution_day: int,
    non_trading_day_rule: str,
    buy_fee_bps: float,
    sell_fee_bps: float,
    min_fee: float,
    sell_tax_bps: float,
    slippage_bps: float,
    dividend_mode: str,
    apply_splits: bool,
    price_column: str,
    execution_price_column: str,
    signal_split_mode: str = "legacy",
    adjustment_semantics: str | None = None,
    calendar_mode: str | None = None,
    calendar_sha256: str | None = None,
    timezone: str = "America/New_York",
    corporate_actions_sha256: str | None = None,
    include_static_allocations: bool = False,
) -> str:
    """Compute canonical SHA-256 digest of all regime-allocation strategy parameters."""
    payload = {
        "signal_instrument": signal_instrument,
        "base_instrument": base_instrument,
        "leveraged_instrument": leveraged_instrument,
        "sma_windows": [int(w) for w in sma_windows],
        "buffer_pct": float(buffer_pct),
        "regime_weights": {
            str(k): {str(ik): float(iv) for ik, iv in sorted(v.items())}
            for k, v in sorted(regime_weights.items())
        },
        "initial_capital": float(initial_capital),
        "contribution_amount": float(contribution_amount),
        "contribution_day": int(contribution_day),
        "non_trading_day_rule": non_trading_day_rule,
        "costs": {
            "buy_fee_bps": float(buy_fee_bps),
            "sell_fee_bps": float(sell_fee_bps),
            "min_fee": float(min_fee),
            "sell_tax_bps": float(sell_tax_bps),
            "slippage_bps": float(slippage_bps),
        },
        "dividend_mode": dividend_mode,
        "apply_splits": bool(apply_splits),
        "price_column": price_column,
        "execution_price_column": execution_price_column,
    }
    if signal_split_mode != "legacy" or adjustment_semantics is not None:
        payload["signal_split_mode"] = signal_split_mode
        payload["adjustment_semantics"] = adjustment_semantics
        payload["signal_action_availability"] = "session_assumed_unverified"
    if calendar_mode is not None:
        payload["calendar_mode"] = calendar_mode
        payload["calendar_sha256"] = calendar_sha256
        payload["timezone"] = timezone
    if corporate_actions_sha256 is not None:
        if not re.fullmatch(r"[0-9a-fA-F]{64}", corporate_actions_sha256):
            raise ContractValidationError("invalid corporate actions SHA-256")
        payload["corporate_actions_sha256"] = corporate_actions_sha256.lower()
    if include_static_allocations:
        payload["static_allocations"] = _static_weights(
            base_instrument, leveraged_instrument
        )
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _load_corporate_actions(
    path: Path | None,
    expected_sha256: str | None,
    instruments: set[str],
) -> tuple[dict[str, tuple[CorporateActionEvent, ...]], dict[str, Any] | None]:
    if path is None:
        if expected_sha256 is not None:
            raise ContractValidationError("corporate actions file is required")
        return {}, None
    if expected_sha256 is None:
        raise ContractValidationError("corporate actions require their SHA-256")
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha256.lower():
        raise ContractValidationError("corporate actions SHA-256 mismatch")
    try:
        document = json.loads(raw)
        if not isinstance(document, dict) or not isinstance(
            document.get("events"), list
        ):
            raise ContractValidationError(
                "corporate actions must contain an events list"
            )
        grouped: dict[str, list[CorporateActionEvent]] = {}
        for record in document["events"]:
            if not isinstance(record, dict):
                raise ContractValidationError("invalid corporate action record")
            instrument = record["instrument"]
            if not isinstance(instrument, str) or instrument not in instruments:
                raise ContractValidationError("unknown corporate action instrument")
            effective = date.fromisoformat(record["effective_session"])
            raw_availability = record.get("available_at")
            availability = None
            if raw_availability is not None:
                if not isinstance(raw_availability, str):
                    raise ContractValidationError(
                        "invalid corporate action availability"
                    )
                try:
                    availability = date.fromisoformat(raw_availability)
                except ValueError:
                    availability = _parse_aware_iso_timestamp(
                        raw_availability, "action availability"
                    )
            event = CorporateActionEvent(
                event_id=record["event_id"],
                effective_session=effective,
                kind=record["kind"],
                value=record["value"],
                source_id=record["source_id"],
                source_version=record["source_version"],
                source_sha256=record["source_sha256"],
                available_at=availability,
            )
            grouped.setdefault(instrument, []).append(event)
    except (KeyError, TypeError, ValueError) as exc:
        raise ContractValidationError(f"invalid corporate actions: {exc}") from exc
    return {key: tuple(events) for key, events in grouped.items()}, {
        "sha256": digest,
        "events": document["events"],
        "availability": "daily_cutoff_assumption_unverified",
    }


def _write_equity_csv(path: Path, curve: list[dict[str, Any]]) -> None:
    if not curve:
        return
    fieldnames = list(curve[0].keys())
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(curve)


def _write_trades_csv(path: Path, result: PortfolioResultBatch) -> None:
    fieldnames = [
        "trade_id",
        "instrument",
        "decision_date",
        "execution_date",
        "side",
        "quantity_delta",
        "execution_price",
        "notional",
        "fee_amount",
        "tax_amount",
        "slippage_amount",
        "reason",
    ]
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for trade in result.trades:
            writer.writerow(
                {
                    "trade_id": trade.trade_id,
                    "instrument": trade.instrument,
                    "decision_date": trade.decision_date.isoformat(),
                    "execution_date": trade.execution_date.isoformat(),
                    "side": trade.side,
                    "quantity_delta": trade.quantity_delta,
                    "execution_price": trade.execution_price,
                    "notional": trade.notional,
                    "fee_amount": trade.fee_amount,
                    "tax_amount": trade.tax_amount,
                    "slippage_amount": trade.slippage_amount,
                    "reason": trade.reason,
                }
            )


def _run_static_allocation(
    strategy_id: str,
    weights: Mapping[str, float],
    market_data: PortfolioMarketData,
    window: CommonEvaluationWindow,
    initial_capital: float,
    cash_flow_schedule: CashFlowScheduleConfig | None,
    execution_config: ExecutionConfig,
) -> PortfolioResultBatch:
    """Compose independently funded B&H sleeves; never transfer cash between them."""
    sleeves = {
        inst: MultiAssetBuyAndHoldStrategy(
            strategy_id=f"{strategy_id}:{inst}",
            initial_capital=initial_capital * weight,
            weights={inst: 1.0},
            cash_flow_schedule=(
                replace(
                    cash_flow_schedule,
                    contribution_amount=cash_flow_schedule.contribution_amount * weight,
                )
                if cash_flow_schedule is not None
                else None
            ),
            execution_config=execution_config,
        ).run(market_data, window)
        for inst, weight in weights.items()
    }
    instruments = tuple(sleeves)
    snapshots = []
    decisions = []
    for rows in zip(*(res.snapshots for res in sleeves.values()), strict=True):
        day = rows[0].session_date
        if any(row.session_date != day for row in rows):
            raise ContractValidationError("static sleeve session mismatch")
        equity = sum(row.total_equity for row in rows)
        source_by_instrument = dict(zip(instruments, rows, strict=True))
        positions = {}
        for inst, empty in rows[0].positions.items():
            pos = (
                source_by_instrument[inst].positions[inst]
                if inst in source_by_instrument
                else empty
            )
            actual_weight = (
                pos.quantity * pos.market_price / equity
                if equity > 0 and pos.market_price is not None
                else 0.0
            )
            positions[inst] = replace(
                pos, target_weight=weights.get(inst, 0.0), actual_weight=actual_weight
            )
        exposure = sum(abs(pos.actual_weight) for pos in positions.values())
        invested = sum(row.cumulative_invested_capital or 0.0 for row in rows)
        snapshots.append(
            replace(
                rows[0],
                snapshot_id=f"{strategy_id}:{market_data.portfolio_id}:{day}",
                strategy_id=strategy_id,
                cash=sum(row.cash for row in rows),
                collateral_reserved=sum(row.collateral_reserved for row in rows),
                positions=positions,
                gross_exposure=exposure,
                net_exposure=sum(pos.actual_weight for pos in positions.values()),
                total_equity=equity,
                turnover=(
                    sum(row.turnover * row.total_equity for row in rows) / equity
                    if equity > 0
                    else 0.0
                ),
                transaction_cost=sum(row.transaction_cost for row in rows),
                max_gross_exposure=max(1.0, exposure),
                external_cash_flow=sum(row.external_cash_flow for row in rows),
                cumulative_invested_capital=invested,
                dividend_income=sum(row.dividend_income for row in rows),
                diagnostics={
                    "rebalancing": "none",
                    "funding": "independent_sleeves",
                    "valuation": rows[0].diagnostics.get("valuation", {}),
                },
            )
        )
        first = len(snapshots) == 1
        decisions.append(
            PortfolioDecision(
                decision_id=f"{strategy_id}:dec:{day}",
                portfolio_id=market_data.portfolio_id,
                strategy_id=strategy_id,
                decision_date=day,
                target_weights={
                    inst: weights.get(inst, 0.0) if first else pos.actual_weight
                    for inst, pos in positions.items()
                },
                reasons={
                    inst: "initial_allocation" if first else "hold_no_rebalance"
                    for inst in positions
                },
            )
        )
    trades = tuple(
        sorted(
            (
                replace(trade, strategy_id=strategy_id)
                for result in sleeves.values()
                for trade in result.trades
            ),
            key=lambda trade: (trade.execution_date, trade.instrument, trade.trade_id),
        )
    )
    return PortfolioResultBatch(
        portfolio_id=market_data.portfolio_id,
        strategy_id=strategy_id,
        initial_capital=initial_capital,
        currency=market_data.currency,
        periods_per_year=market_data.periods_per_year,
        decisions=tuple(decisions),
        trades=trades,
        snapshots=tuple(snapshots),
        assumptions={
            "rebalancing": "none",
            "funding": "independent_sleeves",
            "initial_weights": dict(weights),
            "contribution_weights": dict(weights),
        },
    )


def run_regime_allocation_study(
    *,
    signal_prices: Path,
    signal_manifest: Path,
    signal_instrument: str,
    base_prices: Path,
    base_manifest: Path,
    base_instrument: str,
    leveraged_prices: Path,
    leveraged_manifest: Path,
    leveraged_instrument: str,
    start: date,
    end: date,
    output_dir: Path,
    research_start: date | None = None,
    research_end: date | None = None,
    freeze_record: ParameterFreezeRecord | Path | None = None,
    signal_member: str | None = None,
    base_member: str | None = None,
    leveraged_member: str | None = None,
    price_column: str = "Close",
    execution_price_column: str = "Open",
    sma_windows: Sequence[int] = (10, 250),
    buffer_pct: float = 0.02,
    regime_weights: Mapping[str, Mapping[str, float]] | None = None,
    initial_capital: float = 100000.0,
    contribution_amount: float = 0.0,
    contribution_day: int = 1,
    non_trading_day_rule: str = "next_trading_day",
    buy_fee_bps: float = 0.0,
    sell_fee_bps: float = 0.0,
    min_fee: float = 0.0,
    sell_tax_bps: float = 0.0,
    slippage_bps: float = 0.0,
    dividend_mode: str = "none",
    apply_splits: bool = False,
    currency: str = "USD",
    timezone: str = "America/New_York",
    calendar_id: str = "snapshot-common-calendar",
    periods_per_year: int = 252,
    risk_free_rate: float = 0.0,
    dataset_id: str = "market-data-daily",
    command: Sequence[str] | None = None,
    signal_split_mode: str = "legacy",
    adjustment_semantics: str | None = None,
    calendar: Path | None = None,
    calendar_sha256: str | None = None,
    calendar_mode: str | None = None,
    corporate_actions: Path | None = None,
    corporate_actions_sha256: str | None = None,
    include_static_allocations: bool = False,
) -> dict[str, Any]:
    """Run regime comparison, optionally adding independently funded B&H baselines."""
    if start > end:
        raise ContractValidationError("start must not follow end")
    if (research_start is None) != (research_end is None):
        raise ContractValidationError(
            "research_start and research_end must be supplied together"
        )
    if research_start is not None and research_end is not None:
        if research_start > research_end:
            raise ContractValidationError("research_start must not follow research_end")
        if research_end >= start:
            raise ContractValidationError(
                f"research_end {research_end.isoformat()} must strictly precede "
                f"OOS start {start.isoformat()} (windows must not overlap)"
            )
    if output_dir.exists():
        raise ContractValidationError(f"Output directory already exists: {output_dir}")

    actions_by_instrument, action_provenance = _load_corporate_actions(
        corporate_actions,
        corporate_actions_sha256,
        {signal_instrument, base_instrument, leveraged_instrument},
    )
    effective_weights = (
        dict(regime_weights)
        if regime_weights is not None
        else {
            "warmup": {},
            "all_above": {leveraged_instrument: 1.0},
            "partial_above": {base_instrument: 1.0},
            "all_below": {},
        }
    )
    static_allocations = (
        _static_weights(base_instrument, leveraged_instrument)
        if include_static_allocations
        else {}
    )
    param_hash = compute_regime_parameter_hash(
        signal_instrument=signal_instrument,
        base_instrument=base_instrument,
        leveraged_instrument=leveraged_instrument,
        sma_windows=sma_windows,
        buffer_pct=buffer_pct,
        regime_weights=effective_weights,
        initial_capital=initial_capital,
        contribution_amount=contribution_amount,
        contribution_day=contribution_day,
        non_trading_day_rule=non_trading_day_rule,
        buy_fee_bps=buy_fee_bps,
        sell_fee_bps=sell_fee_bps,
        min_fee=min_fee,
        sell_tax_bps=sell_tax_bps,
        slippage_bps=slippage_bps,
        dividend_mode=dividend_mode,
        apply_splits=apply_splits,
        price_column=price_column,
        execution_price_column=execution_price_column,
        signal_split_mode=signal_split_mode,
        adjustment_semantics=adjustment_semantics,
        calendar_mode="explicit" if calendar is not None else calendar_mode,
        calendar_sha256=calendar_sha256,
        timezone=timezone,
        corporate_actions_sha256=(
            action_provenance["sha256"] if action_provenance is not None else None
        ),
        include_static_allocations=include_static_allocations,
    )

    try:
        tz = ZoneInfo(timezone)
    except ZoneInfoNotFoundError as exc:
        raise ContractValidationError(f"invalid timezone: {timezone!r}") from exc

    loaded_freeze: ParameterFreezeRecord | None = None
    if isinstance(freeze_record, Path):
        try:
            raw_freeze = json.loads(freeze_record.read_text())
            if not isinstance(raw_freeze, Mapping):
                raise ContractValidationError(
                    "freeze_record file must contain a JSON object"
                )
            loaded_freeze = ParameterFreezeRecord(
                freeze_id=raw_freeze["freeze_id"],
                parameter_hash=raw_freeze["parameter_hash"],
                research_start=date.fromisoformat(raw_freeze["research_start"]),
                research_end=date.fromisoformat(raw_freeze["research_end"]),
                frozen_at=raw_freeze["frozen_at"],
                freeze_source=raw_freeze["freeze_source"],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ContractValidationError(
                f"invalid freeze_record file {freeze_record}: {exc}"
            ) from exc
    elif freeze_record is not None:
        if not isinstance(freeze_record, ParameterFreezeRecord):
            raise ContractValidationError(
                "freeze_record must be a ParameterFreezeRecord or Path"
            )
        loaded_freeze = freeze_record

    frozen_dt: datetime | None = None
    oos_start_boundary: datetime | None = None
    if loaded_freeze is not None:
        if research_start is None or research_end is None:
            raise ContractValidationError(
                "freeze_record requires explicit research_start and research_end"
            )
        if (
            loaded_freeze.research_start != research_start
            or loaded_freeze.research_end != research_end
        ):
            raise ContractValidationError(
                "freeze_record research window does not match requested research window"
            )
        if loaded_freeze.parameter_hash.lower() != param_hash.lower():
            raise ContractValidationError(
                f"frozen parameter hash mismatch: expected {loaded_freeze.parameter_hash}, "
                f"got {param_hash}"
            )
        frozen_dt = loaded_freeze.parsed_frozen_at()
        oos_start_boundary = datetime(
            start.year, start.month, start.day, 0, 0, 0, tzinfo=tz
        )
        if frozen_dt >= oos_start_boundary:
            raise ContractValidationError(
                f"frozen_at {loaded_freeze.frozen_at} must strictly precede "
                f"OOS start boundary {oos_start_boundary.isoformat()}"
            )
        study_mode = "out_of_sample_unverified_freeze"
        freeze_status = "unverified"
        parameters_frozen_before_oos = False
        freeze_verification: dict[str, Any] = {
            "record_provided": True,
            "parameter_consistency": "consistent",
            "temporal_consistency": "unverified",
            "prior_freeze_verification": "unverified",
            "independent_evidence_verified": False,
            "reason": "no_independent_timestamp_evidence_verifier",
        }
        freeze_basis: dict[str, Any] = {
            "freeze_id": loaded_freeze.freeze_id,
            "frozen_at": loaded_freeze.frozen_at,
            "freeze_source": loaded_freeze.freeze_source,
            "research_start": loaded_freeze.research_start.isoformat(),
            "research_end": loaded_freeze.research_end.isoformat(),
            "research_cutoff_boundary": None,
            "oos_start_boundary": oos_start_boundary.isoformat(),
            "evidence_note": (
                "Self-declared frozen_at and freeze_source are consistency metadata only "
                "and do not establish independent proof of prior freeze."
            ),
        }
    else:
        study_mode = (
            "fixed_parameter_research_carryover"
            if research_start is not None
            else "fixed_parameter_backtest"
        )
        freeze_status = "unverified"
        parameters_frozen_before_oos = False
        freeze_verification = {
            "record_provided": False,
            "parameter_consistency": "not_provided",
            "temporal_consistency": "not_provided",
            "prior_freeze_verification": "unverified",
            "independent_evidence_verified": False,
            "reason": "no_freeze_record_provided",
        }
        freeze_basis = {"reason": "no_external_pre_oos_freeze_record"}

    include_actions = (
        dividend_mode != "none"
        or apply_splits
        or signal_split_mode == "raw_split_aware"
    )
    adj_sem = adjustment_semantics

    specs = [
        (signal_instrument, signal_prices, signal_manifest, signal_member),
        (base_instrument, base_prices, base_manifest, base_member),
        (leveraged_instrument, leveraged_prices, leveraged_manifest, leveraged_member),
    ]
    assets: dict[str, MarketData] = {}
    exec_assets: dict[str, MarketData] = {}
    for inst, p_path, m_path, mem in specs:
        if inst in assets:
            continue
        loader = SnapshotDataInput(m_path, dataset_id=dataset_id)
        assets[inst] = loader.load(
            p_path,
            instrument=inst,
            price_field=price_column,
            member=mem,
            include_actions=include_actions,
            price_unit=currency,
            adjustment_semantics=adj_sem,
            require_split_actions=apply_splits
            or (signal_split_mode == "raw_split_aware" and inst == signal_instrument),
            require_dividend_actions=dividend_mode != "none",
        )
        if inst in actions_by_instrument:
            assets[inst] = replace(
                assets[inst], corporate_actions=actions_by_instrument[inst]
            )
        if execution_price_column:
            exec_assets[inst] = loader.load(
                p_path,
                instrument=inst,
                price_field=execution_price_column,
                member=mem,
                include_actions=False,
                price_unit=currency,
                adjustment_semantics=adj_sem,
            )

    if loaded_freeze is not None and frozen_dt is not None and research_end is not None:
        # Availability evidence must cover all research inputs, not just signal
        # prices. A session date alone does not prove when a price was available.
        latest_known: datetime | None = None
        latest_session: date | None = None
        complete = True
        for asset_md in (*assets.values(), *exec_assets.values()):
            for obs in asset_md.observations:
                if obs.session_date > research_end:
                    continue
                if latest_session is None or obs.session_date > latest_session:
                    latest_session = obs.session_date
                available_at = obs.available_at
                if (
                    not isinstance(available_at, datetime)
                    or available_at.tzinfo is None
                    or available_at.utcoffset() is None
                ):
                    complete = False
                    continue
                available_local = available_at.astimezone(tz)
                if latest_known is None or available_local > latest_known:
                    latest_known = available_local

        for series in assets.values():
            for event in series.corporate_actions:
                if event.effective_session > research_end:
                    continue
                if latest_session is None or event.effective_session > latest_session:
                    latest_session = event.effective_session
                available_at = event.available_at
                if not isinstance(available_at, datetime):
                    complete = False
                    continue
                available_local = available_at.astimezone(tz)
                if latest_known is None or available_local > latest_known:
                    latest_known = available_local

        # A known timestamp is a necessary lower bound even with partial evidence.
        if latest_known is not None and frozen_dt < latest_known:
            raise ContractValidationError(
                f"frozen_at {loaded_freeze.frozen_at} precedes research data availability "
                f"cutoff {latest_known.isoformat()}"
            )

        availability_complete = complete and latest_known is not None
        date_floor = (
            datetime(
                latest_session.year,
                latest_session.month,
                latest_session.day,
                tzinfo=tz,
            )
            if latest_session is not None
            else None
        )
        if (
            not availability_complete
            and date_floor is not None
            and frozen_dt < date_floor
        ):
            raise ContractValidationError(
                f"frozen_at {loaded_freeze.frozen_at} precedes the latest research "
                f"session date boundary {date_floor.isoformat()}"
            )

        freeze_basis["research_session_date_boundary"] = (
            date_floor.isoformat() if date_floor is not None else None
        )
        freeze_basis["latest_known_available_at"] = (
            latest_known.isoformat() if latest_known is not None else None
        )
        freeze_basis["research_cutoff_boundary"] = (
            latest_known.isoformat() if availability_complete else None
        )
        freeze_verification["temporal_consistency"] = (
            "consistent" if availability_complete else "unverified"
        )
        freeze_verification["temporal_consistency_reason"] = (
            "research_input_availability_consistent"
            if availability_complete
            else "research_input_availability_incomplete"
        )

    sim_start = research_start if research_start is not None else start
    state_continuity = (
        "continuous_carryover"
        if research_start is not None
        else "warmup_only_fresh_capital"
    )
    if calendar is not None:
        if calendar_mode not in (None, "explicit") or calendar_sha256 is None:
            raise ContractValidationError("explicit calendar requires its SHA-256")
        raw_calendar = calendar.read_bytes()
        digest = hashlib.sha256(raw_calendar).hexdigest()
        if digest != calendar_sha256:
            raise ContractValidationError("calendar SHA-256 mismatch")
        document = json.loads(raw_calendar)
        sessions, coverage_start, coverage_end = _sessions(document)
        if (
            not isinstance(document.get("source"), str)
            or not document["source"].strip()
        ):
            raise ContractValidationError("calendar source is required")
        if document.get("timezone") != timezone:
            raise ContractValidationError("calendar timezone mismatch")
        if not coverage_start <= sim_start <= end <= coverage_end:
            raise ContractValidationError("requested dates outside calendar coverage")
        calendar_info = {
            "id": document["id"],
            "version": document["version"],
            "source": document["source"],
            "timezone": timezone,
            "coverage_start": str(coverage_start),
            "coverage_end": str(coverage_end),
            "sha256": digest,
            "mode": "explicit",
        }
        calendar_id = document["id"]
        calendar = tuple(d for d in sessions if sim_start <= d <= end)
    elif calendar_mode == "observed_union" and calendar_sha256 is None:
        observed = {
            obs.session_date
            for series in assets.values()
            for obs in series.observations
        }
        calendar = tuple(sorted(d for d in observed if sim_start <= d <= end))
        calendar_info = {
            "id": "observed-union",
            "version": "unversioned",
            "source": "instrument observations",
            "timezone": timezone,
            "coverage_start": str(sim_start),
            "coverage_end": str(end),
            "sha256": None,
            "mode": "observed_union",
            "limitation": "exploratory union cannot prove complete market sessions",
        }
        calendar_id = "observed-union"
    else:
        raise ContractValidationError(
            "supply an explicit calendar or select observed_union for exploration"
        )
    if not calendar:
        raise ContractValidationError(
            "no common trading sessions fall within [start, end]"
        )
    # Validate against the requested interval before narrowing the window to
    # its first and last listed sessions. Otherwise a boundary event may vanish.
    session_set = set(calendar)
    for instrument, events in actions_by_instrument.items():
        for event in events:
            if (
                sim_start <= event.effective_session <= end
                and event.effective_session not in session_set
            ):
                raise ContractValidationError(
                    f"corporate action session missing from calendar for {instrument!r}: "
                    f"{event.effective_session.isoformat()}"
                )

    research_sessions: tuple[date, ...] = ()
    oos_sessions: tuple[date, ...] = ()
    gap_sessions: tuple[date, ...] = ()
    if research_start is not None and research_end is not None:
        research_sessions = tuple(
            d for d in calendar if research_start <= d <= research_end
        )
        oos_sessions = tuple(d for d in calendar if start <= d <= end)
        gap_sessions = tuple(d for d in calendar if research_end < d < start)
        if not research_sessions:
            raise ContractValidationError(
                f"no common trading sessions fall within research window "
                f"[{research_start.isoformat()}, {research_end.isoformat()}]"
            )
        if not oos_sessions:
            raise ContractValidationError(
                f"no common trading sessions fall within OOS window "
                f"[{start.isoformat()}, {end.isoformat()}]"
            )

    pmd = PortfolioMarketData(
        portfolio_id=f"regime-{base_instrument}-{leveraged_instrument}".lower(),
        assets=assets,
        execution_prices=exec_assets if exec_assets else None,
        calendar=calendar,
        calendar_id=calendar_id,
        timezone=timezone,
        currency=currency,
        periods_per_year=periods_per_year,
    )
    cutoff = sim_start - timedelta(days=1)
    window = CommonEvaluationWindow(
        start=calendar[0],
        end=calendar[-1],
        training_cutoffs={inst: cutoff for inst in assets},
    )

    rules = tuple(
        SmaBandRule(name=f"sma{w}", window=w, buffer_pct=buffer_pct)
        for w in sma_windows
    )
    detector_cfg = RegimeDetectorConfig(
        signal_instrument=signal_instrument,
        rules=rules,
        split_mode=signal_split_mode,
    )
    alloc_cfg = RegimeAllocationConfig(
        detector_config=detector_cfg,
        regime_weights=effective_weights,
        max_gross_exposure=1.0,
    )
    exec_cfg = ExecutionConfig(
        buy_fee_bps=buy_fee_bps,
        sell_fee_bps=sell_fee_bps,
        min_fee=min_fee,
        sell_tax_bps=sell_tax_bps,
        slippage_bps=slippage_bps,
        execution_price_semantics=(
            "next_session_open"
            if execution_price_column == "Open"
            else "next_session_close_proxy"
        ),
        dividend_mode=dividend_mode,
        apply_splits=apply_splits,
    )
    cf_cfg = (
        CashFlowScheduleConfig(
            contribution_amount=contribution_amount,
            frequency="monthly",
            day_of_month=contribution_day,
            non_trading_day_rule=non_trading_day_rule,
        )
        if contribution_amount > 0.0
        else None
    )

    strategies = {
        "base_buy_and_hold": MultiAssetBuyAndHoldStrategy(
            strategy_id=f"buy_and_hold_{base_instrument.lower()}",
            initial_capital=initial_capital,
            weights={base_instrument: 1.0},
            cash_flow_schedule=cf_cfg,
            execution_config=exec_cfg,
        ),
        "leveraged_buy_and_hold": MultiAssetBuyAndHoldStrategy(
            strategy_id=f"buy_and_hold_{leveraged_instrument.lower()}",
            initial_capital=initial_capital,
            weights={leveraged_instrument: 1.0},
            cash_flow_schedule=cf_cfg,
            execution_config=exec_cfg,
        ),
        "three_state_regime": RegimeAllocationStrategy(
            strategy_id="three_state_regime",
            initial_capital=initial_capital,
            allocation_config=alloc_cfg,
            execution_config=exec_cfg,
            cash_flow_schedule=cf_cfg,
        ),
    }

    evaluator = PortfolioEvaluator(risk_free_rate=risk_free_rate)
    results = {name: strat.run(pmd, window) for name, strat in strategies.items()}
    for name, weights in static_allocations.items():
        results[name] = _run_static_allocation(
            name, weights, pmd, window, initial_capital, cf_cfg, exec_cfg
        )

    def _build_period_block(
        *,
        period_type: str,
        req_start: date,
        req_end: date,
        eval_start: date | None,
        eval_end: date | None,
        actual_sessions: tuple[date, ...],
        prior_session: date | None,
    ) -> dict[str, Any]:
        p_metrics = {
            name: {
                m.name: m.value
                for m in evaluator.evaluate(
                    res, period_start=eval_start, period_end=eval_end
                ).items
            }
            for name, res in results.items()
        }
        p_comparisons = {
            f"vs_{name}": {
                m.name: m.value
                for m in evaluator.compare_baseline(
                    results["three_state_regime"],
                    results[name],
                    period_start=eval_start,
                    period_end=eval_end,
                ).items
            }
            for name in (
                "base_buy_and_hold",
                "leveraged_buy_and_hold",
                *static_allocations,
            )
        }
        return {
            "period_type": period_type,
            "requested_window": {
                "start": req_start.isoformat(),
                "end": req_end.isoformat(),
            },
            "window": {
                "start": actual_sessions[0].isoformat(),
                "end": actual_sessions[-1].isoformat(),
            },
            "prior_session": prior_session.isoformat()
            if prior_session is not None
            else None,
            "metrics": p_metrics,
            "comparisons": p_comparisons,
        }

    full_block = _build_period_block(
        period_type="full_simulation",
        req_start=sim_start,
        req_end=end,
        eval_start=None,
        eval_end=None,
        actual_sessions=calendar,
        prior_session=None,
    )
    periods_out: dict[str, Any] = {}
    gap_window: dict[str, Any] | None = None
    if research_start is not None and research_end is not None:
        oos_prior_candidates = [d for d in calendar if d < oos_sessions[0]]
        oos_prior = oos_prior_candidates[-1] if oos_prior_candidates else None
        periods_out["research"] = _build_period_block(
            period_type="research",
            req_start=research_start,
            req_end=research_end,
            eval_start=research_start,
            eval_end=research_end,
            actual_sessions=research_sessions,
            prior_session=None,
        )
        periods_out["out_of_sample"] = _build_period_block(
            period_type="out_of_sample",
            req_start=start,
            req_end=end,
            eval_start=start,
            eval_end=end,
            actual_sessions=oos_sessions,
            prior_session=oos_prior,
        )
        gap_window = {
            "has_gap_sessions": bool(gap_sessions),
            "session_count": len(gap_sessions),
            "first_session": gap_sessions[0].isoformat() if gap_sessions else None,
            "last_session": gap_sessions[-1].isoformat() if gap_sessions else None,
            "handling": (
                "gap_sessions_maintain_continuous_state_and_are_excluded_from_"
                "research_and_oos_metrics"
            ),
        }
    periods_out["full"] = full_block
    metrics_out = full_block["metrics"]
    comparisons_out = full_block["comparisons"]

    output_dir.mkdir(parents=True, exist_ok=False)
    for name, res in results.items():
        curve = evaluator.equity_curve(res)
        for row, snapshot in zip(curve, res.snapshots, strict=True):
            row["valuation"] = json.dumps(
                (snapshot.diagnostics or {}).get("valuation", {}), sort_keys=True
            )
        _write_equity_csv(output_dir / f"{name}_equity.csv", curve)
        _write_trades_csv(output_dir / f"{name}_trades.csv", res)

    comparison_payload: dict[str, Any] = {
        "portfolio_id": pmd.portfolio_id,
        "study_mode": study_mode,
        "parameters_frozen_before_oos": parameters_frozen_before_oos,
        "freeze_status": freeze_status,
        "freeze_verification": freeze_verification,
        "window": {"start": calendar[0].isoformat(), "end": calendar[-1].isoformat()},
        "metrics": metrics_out,
        "comparisons": comparisons_out,
        "periods": periods_out,
        "gap_window": gap_window,
    }
    if static_allocations:
        comparison_payload["static_allocations"] = static_allocations
    (output_dir / "comparison.json").write_text(
        json.dumps(comparison_payload, indent=2, allow_nan=False) + "\n"
    )

    run_payload = {
        "mode": "exploration",
        "method": "regime-allocation",
        "study_mode": study_mode,
        "parameters_frozen_before_oos": parameters_frozen_before_oos,
        "freeze_status": freeze_status,
        "freeze_verification": freeze_verification,
        "freeze_basis": freeze_basis,
        "parameter_hash": param_hash,
        "state_continuity": state_continuity,
        "evaluation_periods": list(periods_out.keys()),
        "research_window": (
            {
                "start": research_start.isoformat(),
                "end": research_end.isoformat(),
            }
            if research_start is not None and research_end is not None
            else None
        ),
        "research_cutoff": research_end.isoformat()
        if research_end is not None
        else None,
        "evaluation_window": {"start": start.isoformat(), "end": end.isoformat()},
        "oos_window": (
            {"start": start.isoformat(), "end": end.isoformat()}
            if research_start is not None
            else None
        ),
        "gap_window": gap_window,
        "full_simulation_window": {
            "start": calendar[0].isoformat(),
            "end": calendar[-1].isoformat(),
        },
        "window": {"start": calendar[0].isoformat(), "end": calendar[-1].isoformat()},
        "signal_instrument": signal_instrument,
        "base_instrument": base_instrument,
        "leveraged_instrument": leveraged_instrument,
        "sma_windows": list(sma_windows),
        "buffer_pct": buffer_pct,
        "regime_weights": effective_weights,
        "initial_capital": initial_capital,
        "contribution_amount": contribution_amount,
        "contribution_day": contribution_day,
        "non_trading_day_rule": non_trading_day_rule,
        "costs": {
            "buy_fee_bps": buy_fee_bps,
            "sell_fee_bps": sell_fee_bps,
            "min_fee": min_fee,
            "sell_tax_bps": sell_tax_bps,
            "slippage_bps": slippage_bps,
        },
        "dividend_mode": dividend_mode,
        "apply_splits": apply_splits,
        "signal_split_mode": signal_split_mode,
        "signal_action_availability": "session_assumed_unverified"
        if signal_split_mode == "raw_split_aware"
        else "unverified",
        "calendar": calendar_info,
        "corporate_actions": action_provenance,
        "provenance": {
            inst: {
                "snapshot_id": md.snapshot_id,
                "member": md.member,
                "input_sha256": md.input_sha256,
                "source_id": md.source_id,
                "adjustment_semantics": md.adjustment_semantics,
            }
            for inst, md in assets.items()
        },
        "python": platform.python_version(),
        "platform": platform.platform(),
        "selective_prediction_version": importlib.metadata.version(
            "selective-prediction"
        ),
        "command": list(command) if command is not None else None,
    }
    if static_allocations:
        run_payload["static_allocations"] = static_allocations
        run_payload["static_allocation_funding"] = "independent_sleeves_no_rebalance"
    (output_dir / "run.json").write_text(
        json.dumps(run_payload, indent=2, allow_nan=False) + "\n"
    )
    return comparison_payload


def run_from_cli_args(
    args: Any, *, command: Sequence[str] | None = None
) -> dict[str, Any]:
    """Execute regime-allocation study from parsed CLI arguments."""
    regime_weights = None
    if getattr(args, "regime_weights_json", None):
        regime_weights = json.loads(args.regime_weights_json)
    return run_regime_allocation_study(
        signal_prices=args.signal_prices,
        signal_manifest=args.signal_manifest,
        signal_member=args.signal_member,
        signal_instrument=args.signal_instrument,
        base_prices=args.base_prices,
        base_manifest=args.base_manifest,
        base_member=args.base_member,
        base_instrument=args.base_instrument,
        leveraged_prices=args.leveraged_prices,
        leveraged_manifest=args.leveraged_manifest,
        leveraged_member=args.leveraged_member,
        leveraged_instrument=args.leveraged_instrument,
        start=args.start,
        end=args.end,
        output_dir=args.output,
        research_start=getattr(args, "research_start", None),
        research_end=getattr(args, "research_end", None),
        freeze_record=getattr(args, "freeze_record", None),
        price_column=args.price_column,
        execution_price_column=args.execution_price_column,
        sma_windows=tuple(args.sma_windows),
        buffer_pct=args.buffer_pct,
        regime_weights=regime_weights,
        initial_capital=args.initial_capital,
        contribution_amount=args.contribution_amount,
        contribution_day=args.contribution_day,
        non_trading_day_rule=args.non_trading_day_rule,
        buy_fee_bps=args.buy_fee_bps if args.buy_fee_bps is not None else args.fee_bps,
        sell_fee_bps=args.sell_fee_bps
        if args.sell_fee_bps is not None
        else args.fee_bps,
        min_fee=args.min_fee,
        sell_tax_bps=args.sell_tax_bps,
        slippage_bps=args.slippage_bps,
        dividend_mode=args.dividend_mode,
        apply_splits=args.apply_splits,
        signal_split_mode=args.signal_split_mode,
        adjustment_semantics=args.adjustment_semantics,
        calendar=args.calendar,
        calendar_sha256=args.calendar_sha256,
        calendar_mode=args.calendar_mode,
        corporate_actions=getattr(args, "corporate_actions", None),
        corporate_actions_sha256=getattr(args, "corporate_actions_sha256", None),
        include_static_allocations=getattr(args, "include_static_allocations", False),
        currency=args.currency,
        timezone=args.timezone,
        risk_free_rate=args.risk_free_rate,
        dataset_id=args.dataset_id or "market-data-daily",
        command=command if command is not None else sys.argv,
    )
