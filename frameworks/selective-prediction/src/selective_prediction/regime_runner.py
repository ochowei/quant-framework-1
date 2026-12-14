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
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .contracts import ContractValidationError, MarketData
from .data import SnapshotDataInput
from .portfolio_contracts import (
    CommonEvaluationWindow,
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


@dataclass(frozen=True, slots=True)
class ParameterFreezeRecord:
    """Explicit pre-OOS parameter freeze artifact for verifiable out-of-sample studies."""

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
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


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
) -> dict[str, Any]:
    """Run 3-way comparison: base B&H, leveraged B&H, and 3-state regime with verifiable freeze."""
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
    )

    loaded_freeze: ParameterFreezeRecord | None = None
    if isinstance(freeze_record, Path):
        raw_freeze = json.loads(freeze_record.read_text())
        loaded_freeze = ParameterFreezeRecord(
            freeze_id=raw_freeze["freeze_id"],
            parameter_hash=raw_freeze["parameter_hash"],
            research_start=date.fromisoformat(raw_freeze["research_start"]),
            research_end=date.fromisoformat(raw_freeze["research_end"]),
            frozen_at=raw_freeze["frozen_at"],
            freeze_source=raw_freeze["freeze_source"],
        )
    elif freeze_record is not None:
        loaded_freeze = freeze_record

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
        study_mode = "out_of_sample_frozen"
        freeze_status = "verified_from_freeze_record"
        parameters_frozen_before_oos = True
        freeze_basis: dict[str, Any] = {
            "freeze_id": loaded_freeze.freeze_id,
            "frozen_at": loaded_freeze.frozen_at,
            "freeze_source": loaded_freeze.freeze_source,
            "research_start": loaded_freeze.research_start.isoformat(),
            "research_end": loaded_freeze.research_end.isoformat(),
        }
    else:
        study_mode = (
            "fixed_parameter_research_carryover"
            if research_start is not None
            else "fixed_parameter_backtest"
        )
        freeze_status = "unverified"
        parameters_frozen_before_oos = False
        freeze_basis = {"reason": "no_external_pre_oos_freeze_record"}

    include_actions = dividend_mode != "none" or apply_splits
    adj_sem = (
        "total_return_proxy" if price_column == "Adj Close" else "unadjusted_close"
    )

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

    # Common trading calendar over [sim_start, end] from intersection of traded assets
    sim_start = research_start if research_start is not None else start
    state_continuity = (
        "continuous_carryover"
        if research_start is not None
        else "warmup_only_fresh_capital"
    )
    traded_dates = set.intersection(
        *(
            {obs.session_date for obs in assets[inst].observations}
            for inst in (base_instrument, leveraged_instrument)
        )
    )
    calendar = tuple(sorted(d for d in traded_dates if sim_start <= d <= end))
    if not calendar:
        raise ContractValidationError(
            "no common trading sessions fall within [start, end]"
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
    metrics_out = {
        name: {m.name: m.value for m in evaluator.evaluate(res).items}
        for name, res in results.items()
    }
    comparisons_out = {
        "vs_base_buy_and_hold": {
            m.name: m.value
            for m in evaluator.compare_baseline(
                results["three_state_regime"], results["base_buy_and_hold"]
            ).items
        },
        "vs_leveraged_buy_and_hold": {
            m.name: m.value
            for m in evaluator.compare_baseline(
                results["three_state_regime"], results["leveraged_buy_and_hold"]
            ).items
        },
    }

    output_dir.mkdir(parents=True, exist_ok=False)
    for name, res in results.items():
        _write_equity_csv(
            output_dir / f"{name}_equity.csv", evaluator.equity_curve(res)
        )
        _write_trades_csv(output_dir / f"{name}_trades.csv", res)

    comparison_payload = {
        "portfolio_id": pmd.portfolio_id,
        "window": {"start": calendar[0].isoformat(), "end": calendar[-1].isoformat()},
        "metrics": metrics_out,
        "comparisons": comparisons_out,
    }
    (output_dir / "comparison.json").write_text(
        json.dumps(comparison_payload, indent=2, allow_nan=False) + "\n"
    )

    run_payload = {
        "mode": "exploration",
        "method": "regime-allocation",
        "study_mode": study_mode,
        "parameters_frozen_before_oos": parameters_frozen_before_oos,
        "freeze_status": freeze_status,
        "freeze_basis": freeze_basis,
        "parameter_hash": param_hash,
        "state_continuity": state_continuity,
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
        "oos_window": {"start": start.isoformat(), "end": end.isoformat()},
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
        "provenance": {
            inst: {
                "snapshot_id": md.snapshot_id,
                "member": md.member,
                "input_sha256": md.input_sha256,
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
        currency=args.currency,
        risk_free_rate=args.risk_free_rate,
        dataset_id=args.dataset_id or "market-data-daily",
        command=command if command is not None else sys.argv,
    )
