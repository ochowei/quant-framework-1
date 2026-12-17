"""Reproducible runner for causal volatility targeting research studies (SP-062)."""

from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import json
import platform
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .baseline import _sessions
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
)
from .regime_runner import (
    _load_corporate_actions,
    _write_equity_csv,
    _write_trades_csv,
)
from .volatility_targeting import (
    VOLATILITY_REBALANCE_FREQUENCIES,
    VOLATILITY_REBALANCE_TIMINGS,
    VolatilityTargetingConfig,
    VolatilityTargetingStrategy,
)

DEFAULT_TARGET_VOLATILITIES: tuple[float, ...] = (0.10, 0.15, 0.20)
DEFAULT_LOOKBACK_WINDOWS: tuple[int, ...] = (20, 60, 120)
DEFAULT_VT_FREQUENCIES: tuple[str, ...] = VOLATILITY_REBALANCE_FREQUENCIES


def _validate_vt_matrix(
    target_volatilities: Sequence[float],
    lookback_windows: Sequence[int],
    rebalance_frequencies: Sequence[str],
) -> tuple[tuple[float, ...], tuple[int, ...], tuple[str, ...]]:
    if not target_volatilities:
        raise ContractValidationError("target_volatilities must be non-empty")
    if not lookback_windows:
        raise ContractValidationError("lookback_windows must be non-empty")
    if not rebalance_frequencies:
        raise ContractValidationError("rebalance_frequencies must be non-empty")

    norm_vols: list[float] = []
    for raw_v in target_volatilities:
        v = float(raw_v)
        if v <= 0.0:
            raise ContractValidationError(f"target_volatility must be positive: {v}")
        if v not in norm_vols:
            norm_vols.append(v)

    norm_wins: list[int] = []
    for raw_w in lookback_windows:
        w = int(raw_w)
        if w < 2:
            raise ContractValidationError(f"lookback_window must be >= 2: {w}")
        if w not in norm_wins:
            norm_wins.append(w)

    norm_freqs: list[str] = []
    for freq in rebalance_frequencies:
        if freq not in VOLATILITY_REBALANCE_FREQUENCIES:
            raise ContractValidationError(
                f"unsupported rebalance_frequency {freq!r}; expected {VOLATILITY_REBALANCE_FREQUENCIES}"
            )
        if freq not in norm_freqs:
            norm_freqs.append(freq)

    return tuple(norm_vols), tuple(norm_wins), tuple(norm_freqs)


def compute_volatility_targeting_parameter_hash(
    *,
    base_instrument: str,
    leveraged_instrument: str,
    leverage_multiple: float,
    target_volatilities: Sequence[float],
    lookback_windows: Sequence[int],
    rebalance_frequencies: Sequence[str],
    rebalance_timing: str,
    rebalance_tolerance: float,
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
    signal_instrument: str | None = None,
    annualization_factor: float = 252.0,
    signal_split_mode: str = "legacy",
    initial_fallback_exposure: float = 1.0,
    adjustment_semantics: str | None = None,
    calendar_mode: str | None = None,
    calendar_sha256: str | None = None,
    timezone: str = "America/New_York",
    corporate_actions_sha256: str | None = None,
) -> str:
    """Compute canonical SHA-256 digest of all volatility-targeting study parameters."""
    norm_vols, norm_wins, norm_freqs = _validate_vt_matrix(
        target_volatilities, lookback_windows, rebalance_frequencies
    )
    if rebalance_timing not in VOLATILITY_REBALANCE_TIMINGS:
        raise ContractValidationError(f"invalid rebalance_timing {rebalance_timing!r}")
    payload: dict[str, Any] = {
        "strategy": "volatility_targeting",
        "signal_instrument": signal_instrument or base_instrument,
        "base_instrument": base_instrument,
        "leveraged_instrument": leveraged_instrument,
        "leverage_multiple": float(leverage_multiple),
        "target_volatilities": [float(v) for v in norm_vols],
        "lookback_windows": [int(w) for w in norm_wins],
        "rebalance_frequencies": list(norm_freqs),
        "rebalance_timing": rebalance_timing,
        "rebalance_tolerance": float(rebalance_tolerance),
        "annualization_factor": float(annualization_factor),
        "signal_split_mode": signal_split_mode,
        "initial_fallback_exposure": float(initial_fallback_exposure),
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
        "adjustment_semantics": adjustment_semantics,
        "timezone": timezone,
    }
    if calendar_mode is not None:
        payload["calendar_mode"] = calendar_mode
        payload["calendar_sha256"] = calendar_sha256
    if corporate_actions_sha256 is not None:
        if not re.fullmatch(r"[0-9a-fA-F]{64}", corporate_actions_sha256):
            raise ContractValidationError("invalid corporate actions SHA-256")
        payload["corporate_actions_sha256"] = corporate_actions_sha256.lower()
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _vt_strategy_label(target_vol: float, window: int, frequency: str) -> str:
    pct = round(target_vol * 100)
    return f"vt_{pct}_{window}_{frequency}"


def _slice_diagnostics(
    batch: PortfolioResultBatch,
    *,
    base_instrument: str,
    leveraged_instrument: str,
    leverage_multiple: float,
    target_volatility: float | None,
    realized_vol: float | None,
    period_start: date | None,
    period_end: date | None,
) -> dict[str, Any]:
    snaps = [
        s
        for s in batch.snapshots
        if (period_start is None or s.session_date >= period_start)
        and (period_end is None or s.session_date <= period_end)
    ]
    if not snaps:
        return {
            "mean_target_nominal_exposure": None,
            "mean_allocatable_target_nominal_exposure": None,
            "mean_actual_nominal_exposure": None,
            "max_actual_nominal_exposure": None,
            "retained_dividend_cash_ratio": None,
            "clipped_ratio": None,
            "fallback_ratio": None,
            "volatility_target_diff": None,
            "replaced_pending_count": 0,
        }
    n = len(snaps)
    actual_nominals: list[float] = []
    candidate_nominals: list[float] = []
    active_nominals: list[float] = []
    alloc_target_nominals: list[float] = []
    clipped_count = 0
    fallback_count = 0
    replaced_count = 0
    pending_count = 0
    for s in snaps:
        diag = s.diagnostics
        if "actual_nominal_exposure" in diag:
            actual_nominals.append(float(diag["actual_nominal_exposure"]))
        else:
            w_b = s.positions[base_instrument].actual_weight
            w_l = (
                s.positions[leveraged_instrument].actual_weight
                if leveraged_instrument in s.positions
                else 0.0
            )
            actual_nominals.append(w_b + leverage_multiple * w_l)
        if "candidate_target_nominal_exposure" in diag:
            candidate_nominals.append(float(diag["candidate_target_nominal_exposure"]))
        elif "target_nominal_exposure" in diag:
            candidate_nominals.append(float(diag["target_nominal_exposure"]))
        if "active_target_nominal_exposure" in diag:
            active_nominals.append(float(diag["active_target_nominal_exposure"]))
        if "allocatable_target_nominal_exposure" in diag:
            alloc_target_nominals.append(
                float(diag["allocatable_target_nominal_exposure"])
            )
        if diag.get("pending_target_nominal_exposure") is not None:
            pending_count += 1
        if diag.get("clipped"):
            clipped_count += 1
        if diag.get("fallback_reason") is not None:
            fallback_count += 1
        if diag.get("replaced_pending_decision_date") is not None:
            replaced_count += 1

    last_diag = snaps[-1].diagnostics
    if "retained_dividend_cash_ratio" in last_diag:
        ret_div_ratio = float(last_diag["retained_dividend_cash_ratio"])
    elif "retained_dividend_cash" in last_diag and snaps[-1].total_equity > 0:
        ret_div_ratio = (
            float(last_diag["retained_dividend_cash"]) / snaps[-1].total_equity
        )
    else:
        ret_div_ratio = 0.0

    vol_diff = (
        (realized_vol - target_volatility)
        if (realized_vol is not None and target_volatility is not None)
        else None
    )
    mean_actual = sum(actual_nominals) / n
    mean_cand = (
        sum(candidate_nominals) / len(candidate_nominals)
        if candidate_nominals
        else None
    )
    mean_active = (
        sum(active_nominals) / len(active_nominals) if active_nominals else None
    )
    return {
        "mean_candidate_target_nominal_exposure": mean_cand,
        "mean_active_target_nominal_exposure": mean_active,
        "mean_target_nominal_exposure": mean_cand,
        "mean_allocatable_target_nominal_exposure": (
            sum(alloc_target_nominals) / len(alloc_target_nominals)
            if alloc_target_nominals
            else None
        ),
        "mean_actual_nominal_exposure": mean_actual,
        "max_actual_nominal_exposure": max(actual_nominals),
        "exposure_deviation_vs_active": (
            (mean_actual - mean_active) if mean_active is not None else None
        ),
        "exposure_deviation_vs_candidate": (
            (mean_actual - mean_cand) if mean_cand is not None else None
        ),
        "pending_session_count": pending_count,
        "retained_dividend_cash_ratio": ret_div_ratio,
        "clipped_ratio": clipped_count / n if candidate_nominals else None,
        "fallback_ratio": fallback_count / n if candidate_nominals else None,
        "volatility_target_diff": vol_diff,
        "replaced_pending_count": replaced_count,
    }


def _build_market_data_from_snapshot(
    *,
    prices_path: Path,
    manifest_path: Path,
    instrument: str,
    member: str | None,
    price_column: str,
    include_actions: bool,
    dataset_id: str,
    currency: str,
    adjustment_semantics: str | None,
    require_split_actions: bool,
    require_dividend_actions: bool,
    actions: tuple[Any, ...],
) -> tuple[MarketData, dict[str, Any]]:
    loader = SnapshotDataInput(manifest_path, dataset_id=dataset_id)
    md = loader.load(
        prices_path,
        instrument=instrument,
        price_field=price_column,
        member=member,
        include_actions=include_actions,
        price_unit=currency,
        adjustment_semantics=adjustment_semantics,
        require_split_actions=require_split_actions,
        require_dividend_actions=require_dividend_actions,
    )
    if actions:
        md = replace(md, corporate_actions=actions)
    prov = {
        "snapshot": md.snapshot_id,
        "dataset": md.dataset_id,
        "member": md.member,
        "sha256": md.input_sha256,
        "price_field": md.price_field,
        "adjustment_semantics": md.adjustment_semantics,
    }
    return md, prov


def run_volatility_targeting_study(
    *,
    base_prices: Path,
    base_manifest: Path,
    base_instrument: str,
    leveraged_prices: Path,
    leveraged_manifest: Path,
    leveraged_instrument: str,
    leverage_multiple: float,
    start: date,
    end: date,
    output_dir: Path,
    signal_prices: Path | None = None,
    signal_manifest: Path | None = None,
    signal_member: str | None = None,
    signal_instrument: str | None = None,
    research_start: date | None = None,
    research_end: date | None = None,
    base_member: str | None = None,
    leveraged_member: str | None = None,
    target_volatilities: Sequence[float] = DEFAULT_TARGET_VOLATILITIES,
    lookback_windows: Sequence[int] = DEFAULT_LOOKBACK_WINDOWS,
    rebalance_frequencies: Sequence[str] = DEFAULT_VT_FREQUENCIES,
    rebalance_timing: str = "auto",
    rebalance_tolerance: float = 0.0,
    annualization_factor: float = 252.0,
    signal_split_mode: str = "legacy",
    initial_fallback_exposure: float = 1.0,
    price_column: str = "Close",
    execution_price_column: str = "Open",
    initial_capital: float = 100000.0,
    contribution_amount: float = 0.0,
    contribution_day: int = 1,
    non_trading_day_rule: str = "next_trading_day",
    buy_fee_bps: float = 0.0,
    sell_fee_bps: float = 0.0,
    min_fee: float = 0.0,
    sell_tax_bps: float = 0.0,
    slippage_bps: float = 0.0,
    dividend_mode: str = "cash",
    apply_splits: bool = False,
    currency: str = "USD",
    timezone: str = "America/New_York",
    periods_per_year: int = 252,
    risk_free_rate: float = 0.0,
    dataset_id: str = "market-data-daily",
    command: Sequence[str] | None = None,
    adjustment_semantics: str | None = None,
    calendar: Path | None = None,
    calendar_sha256: str | None = None,
    calendar_mode: str | None = None,
    corporate_actions: Path | None = None,
    corporate_actions_sha256: str | None = None,
) -> dict[str, Any]:
    """Run causal volatility targeting matrix vs 100/0 base Buy and Hold baseline."""
    if base_instrument == leveraged_instrument:
        raise ContractValidationError(
            "volatility targeting requires distinct base and leveraged instruments"
        )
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
                f"research_end {research_end.isoformat()} must strictly precede OOS start {start.isoformat()}"
            )
    if output_dir.exists():
        raise ContractValidationError(f"Output directory already exists: {output_dir}")

    norm_vols, norm_wins, norm_freqs = _validate_vt_matrix(
        target_volatilities, lookback_windows, rebalance_frequencies
    )
    sig_inst = signal_instrument or base_instrument
    actions_by_inst, action_provenance = _load_corporate_actions(
        corporate_actions,
        corporate_actions_sha256,
        {sig_inst, base_instrument, leveraged_instrument},
    )
    resolved_calendar_mode = "explicit" if calendar is not None else calendar_mode
    param_hash = compute_volatility_targeting_parameter_hash(
        signal_instrument=sig_inst,
        base_instrument=base_instrument,
        leveraged_instrument=leveraged_instrument,
        leverage_multiple=leverage_multiple,
        target_volatilities=norm_vols,
        lookback_windows=norm_wins,
        rebalance_frequencies=norm_freqs,
        rebalance_timing=rebalance_timing,
        rebalance_tolerance=rebalance_tolerance,
        annualization_factor=annualization_factor,
        signal_split_mode=signal_split_mode,
        initial_fallback_exposure=initial_fallback_exposure,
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
        adjustment_semantics=adjustment_semantics,
        calendar_mode=resolved_calendar_mode,
        calendar_sha256=calendar_sha256,
        timezone=timezone,
        corporate_actions_sha256=corporate_actions_sha256,
    )

    sim_start = research_start if research_start is not None else start
    include_actions = dividend_mode != "none" or apply_splits

    base_md, base_prov = _build_market_data_from_snapshot(
        prices_path=base_prices,
        manifest_path=base_manifest,
        instrument=base_instrument,
        member=base_member,
        price_column=price_column,
        include_actions=include_actions,
        dataset_id=dataset_id,
        currency=currency,
        adjustment_semantics=adjustment_semantics,
        require_split_actions=apply_splits,
        require_dividend_actions=dividend_mode != "none",
        actions=actions_by_inst.get(base_instrument, ()),
    )
    lev_md, lev_prov = _build_market_data_from_snapshot(
        prices_path=leveraged_prices,
        manifest_path=leveraged_manifest,
        instrument=leveraged_instrument,
        member=leveraged_member,
        price_column=price_column,
        include_actions=include_actions,
        dataset_id=dataset_id,
        currency=currency,
        adjustment_semantics=adjustment_semantics,
        require_split_actions=apply_splits,
        require_dividend_actions=dividend_mode != "none",
        actions=actions_by_inst.get(leveraged_instrument, ()),
    )

    exec_assets: dict[str, MarketData] = {}
    if execution_price_column:
        exec_assets[base_instrument], _ = _build_market_data_from_snapshot(
            prices_path=base_prices,
            manifest_path=base_manifest,
            instrument=base_instrument,
            member=base_member,
            price_column=execution_price_column,
            include_actions=False,
            dataset_id=dataset_id,
            currency=currency,
            adjustment_semantics=adjustment_semantics,
            require_split_actions=False,
            require_dividend_actions=False,
            actions=(),
        )
        exec_assets[leveraged_instrument], _ = _build_market_data_from_snapshot(
            prices_path=leveraged_prices,
            manifest_path=leveraged_manifest,
            instrument=leveraged_instrument,
            member=leveraged_member,
            price_column=execution_price_column,
            include_actions=False,
            dataset_id=dataset_id,
            currency=currency,
            adjustment_semantics=adjustment_semantics,
            require_split_actions=False,
            require_dividend_actions=False,
            actions=(),
        )

    if signal_prices is not None:
        sig_md, sig_prov = _build_market_data_from_snapshot(
            prices_path=signal_prices,
            manifest_path=signal_manifest or base_manifest,
            instrument=sig_inst,
            member=signal_member,
            price_column=price_column,
            include_actions=include_actions,
            dataset_id=dataset_id,
            currency=currency,
            adjustment_semantics=adjustment_semantics,
            require_split_actions=False,
            require_dividend_actions=False,
            actions=actions_by_inst.get(sig_inst, ()),
        )
    else:
        sig_md, sig_prov = base_md, base_prov

    if calendar is not None:
        if calendar_sha256 is None:
            raise ContractValidationError(
                "calendar_sha256 is required when calendar is provided"
            )
        cal_bytes = calendar.read_bytes()
        actual_cal_sha = hashlib.sha256(cal_bytes).hexdigest()
        if actual_cal_sha != calendar_sha256.lower():
            raise ContractValidationError("calendar SHA-256 mismatch")
        doc = json.loads(cal_bytes)
        if isinstance(doc, list):
            cal_dates = tuple(date.fromisoformat(d) for d in doc)
        else:
            cal_dates, _, _ = _sessions(doc)
        cal_id = f"explicit-{actual_cal_sha[:12]}"
    elif calendar_mode == "observed_union":
        cal_dates = tuple(
            sorted(
                {
                    obs.session_date
                    for obs in base_md.observations
                    if sim_start <= obs.session_date <= end
                }
                | {
                    obs.session_date
                    for obs in lev_md.observations
                    if sim_start <= obs.session_date <= end
                }
            )
        )
        cal_id = "observed-union"
    else:
        raise ContractValidationError(
            "Explicit --calendar with --calendar-sha256 or --calendar-mode observed_union is required"
        )

    pmd = PortfolioMarketData(
        portfolio_id=f"vt-{base_instrument}-{leveraged_instrument}",
        assets={base_instrument: base_md, leveraged_instrument: lev_md},
        execution_prices=exec_assets or None,
        calendar=cal_dates,
        calendar_id=cal_id,
        currency=currency,
        timezone=timezone,
        periods_per_year=periods_per_year,
    )
    cutoff = sim_start - timedelta(days=1)
    window = CommonEvaluationWindow(
        start=sim_start,
        end=end,
        training_cutoffs={base_instrument: cutoff, leveraged_instrument: cutoff},
    )
    exec_cfg = ExecutionConfig(
        fee_bps=buy_fee_bps,
        buy_fee_bps=buy_fee_bps,
        sell_fee_bps=sell_fee_bps,
        min_fee=min_fee,
        sell_tax_bps=sell_tax_bps,
        slippage_bps=slippage_bps,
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

    batches: dict[str, PortfolioResultBatch] = {}
    strategy_meta: dict[str, dict[str, Any]] = {}

    # 1. Base 100/0 Buy and Hold baseline
    bh_cfg_base = replace(
        exec_cfg,
        fee_bps=buy_fee_bps,
    )
    bh_pmd = PortfolioMarketData(
        portfolio_id=f"bh-{base_instrument}",
        assets={base_instrument: base_md},
        calendar=cal_dates,
        calendar_id=cal_id,
        currency=currency,
        timezone=timezone,
        periods_per_year=periods_per_year,
    )
    bh_window = CommonEvaluationWindow(
        start=sim_start,
        end=end,
        training_cutoffs={base_instrument: cutoff},
    )
    batches["base_buy_and_hold"] = MultiAssetBuyAndHoldStrategy(
        strategy_id="base_buy_and_hold",
        initial_capital=initial_capital,
        weights={base_instrument: 1.0},
        execution_config=bh_cfg_base,
        cash_flow_schedule=cf_cfg,
    ).run(bh_pmd, bh_window)
    strategy_meta["base_buy_and_hold"] = {
        "kind": "baseline_buy_and_hold",
        "target_volatility": None,
        "lookback_window": None,
        "rebalance_frequency": "none",
    }

    # 2. Volatility targeting matrix
    for tv in norm_vols:
        for win in norm_wins:
            for freq in norm_freqs:
                label = _vt_strategy_label(tv, win, freq)
                cfg = VolatilityTargetingConfig(
                    signal_instrument=sig_inst,
                    base_instrument=base_instrument,
                    leveraged_instrument=leveraged_instrument,
                    target_volatility=tv,
                    lookback_window=win,
                    leverage_multiple=leverage_multiple,
                    rebalance_frequency=freq,
                    rebalance_timing=rebalance_timing,
                    rebalance_tolerance=rebalance_tolerance,
                    annualization_factor=annualization_factor,
                    signal_split_mode=signal_split_mode,
                    initial_fallback_exposure=initial_fallback_exposure,
                )
                batches[label] = VolatilityTargetingStrategy(
                    strategy_id=label,
                    initial_capital=initial_capital,
                    allocation_config=cfg,
                    execution_config=exec_cfg,
                    cash_flow_schedule=cf_cfg,
                ).run(pmd, window, signal_market_data=sig_md)
                strategy_meta[label] = {
                    "kind": "volatility_targeting",
                    "target_volatility": tv,
                    "lookback_window": win,
                    "rebalance_frequency": freq,
                }

    evaluator = PortfolioEvaluator(risk_free_rate=risk_free_rate)
    period_specs: list[tuple[str, date | None, date | None]] = []
    if research_start is not None and research_end is not None:
        period_specs.extend(
            [
                ("research", research_start, research_end),
                ("oos", start, end),
                ("full", research_start, end),
            ]
        )
    else:
        period_specs.append(("full", None, None))

    metrics_rows: list[dict[str, Any]] = []
    comparisons: dict[str, dict[str, Any]] = {}
    periods_summary: dict[str, dict[str, Any]] = {}

    for period_name, p_start, p_end in period_specs:
        base_metrics = {
            item.name: item.value
            for item in evaluator.evaluate(
                batches["base_buy_and_hold"], period_start=p_start, period_end=p_end
            ).items
        }
        period_comp: dict[str, Any] = {}
        period_metrics: dict[str, Any] = {}
        for label, batch in batches.items():
            m = {
                item.name: item.value
                for item in evaluator.evaluate(
                    batch, period_start=p_start, period_end=p_end
                ).items
            }
            meta = strategy_meta[label]
            diag = _slice_diagnostics(
                batch,
                base_instrument=base_instrument,
                leveraged_instrument=leveraged_instrument,
                leverage_multiple=leverage_multiple,
                target_volatility=meta["target_volatility"],
                realized_vol=m.get("annualized_volatility"),
                period_start=p_start,
                period_end=p_end,
            )
            row = {
                "strategy": label,
                "period": period_name,
                "kind": meta["kind"],
                "target_volatility": meta["target_volatility"],
                "lookback_window": meta["lookback_window"],
                "rebalance_frequency": meta["rebalance_frequency"],
                **m,
                **diag,
            }
            metrics_rows.append(row)
            period_metrics[label] = row
            if label != "base_buy_and_hold":
                comp = evaluator.compare_baseline(
                    batch,
                    batches["base_buy_and_hold"],
                    period_start=p_start,
                    period_end=p_end,
                )
                period_comp[label] = (
                    {item.name: item.value for item in comp.items}
                    if hasattr(comp, "items")
                    else comp
                )
        comparisons[period_name] = period_comp
        periods_summary[period_name] = {
            "start": (p_start or sim_start).isoformat(),
            "end": (p_end or end).isoformat(),
            "base_buy_and_hold_annualized_twr": base_metrics.get("annualized_twr"),
            "base_buy_and_hold_mdd": base_metrics.get("mdd"),
        }

    output_dir.mkdir(parents=True, exist_ok=False)
    eq_dir = output_dir / "equity"
    tr_dir = output_dir / "trades"
    eq_dir.mkdir()
    tr_dir.mkdir()
    for label, batch in batches.items():
        eq_rows = [
            {
                "date": snap.session_date.isoformat(),
                "total_equity": snap.total_equity,
                "cash": snap.cash,
                "gross_exposure": snap.gross_exposure,
                "net_exposure": snap.net_exposure,
                "turnover": snap.turnover,
                "transaction_cost": snap.transaction_cost,
                "external_cash_flow": snap.external_cash_flow,
                "cumulative_invested_capital": snap.cumulative_invested_capital,
                "dividend_income": snap.dividend_income,
                "estimated_volatility": snap.diagnostics.get("estimated_volatility"),
                "target_nominal_exposure": snap.diagnostics.get(
                    "target_nominal_exposure"
                ),
                "allocatable_target_nominal_exposure": snap.diagnostics.get(
                    "allocatable_target_nominal_exposure"
                ),
                "actual_nominal_exposure": snap.diagnostics.get(
                    "actual_nominal_exposure"
                ),
                "retained_dividend_cash": snap.diagnostics.get(
                    "retained_dividend_cash"
                ),
                "retained_dividend_cash_ratio": snap.diagnostics.get(
                    "retained_dividend_cash_ratio"
                ),
                "clipped": snap.diagnostics.get("clipped"),
                "fallback_reason": snap.diagnostics.get("fallback_reason"),
            }
            for snap in batch.snapshots
        ]
        _write_equity_csv(eq_dir / f"{label}.csv", eq_rows)
        _write_trades_csv(tr_dir / f"{label}.csv", batch)

    fieldnames = list(metrics_rows[0].keys())
    with (output_dir / "metrics.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in metrics_rows:
            writer.writerow(row)

    (output_dir / "comparison.json").write_text(
        json.dumps(comparisons, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )

    run_provenance = {
        "study": "volatility_targeting",
        "parameter_hash": param_hash,
        "base_instrument": base_instrument,
        "leveraged_instrument": leveraged_instrument,
        "signal_instrument": sig_inst,
        "leverage_multiple": leverage_multiple,
        "calendar_id": cal_id,
        "calendar_mode": resolved_calendar_mode,
        "strategy_count": len(batches),
        "periods": periods_summary,
        "inputs": {
            "signal": sig_prov,
            "base": base_prov,
            "leveraged": lev_prov,
            "corporate_actions": action_provenance,
        },
        "command": list(command) if command is not None else None,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "selective_prediction_version": importlib.metadata.version(
            "selective-prediction"
        ),
    }
    (output_dir / "run.json").write_text(
        json.dumps(run_provenance, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )

    return {
        "study": "volatility_targeting",
        "parameter_hash": param_hash,
        "strategy_count": len(batches),
        "periods": periods_summary,
        "metrics_rows": metrics_rows,
        "comparisons": comparisons,
        "output": str(output_dir),
    }


def run_from_cli_args(
    args: Any, *, command: Sequence[str] | None = None
) -> dict[str, Any]:
    """Adapter from selective_prediction.cli parsed arguments."""
    target_vols = (
        tuple(float(v) for v in args.target_volatilities)
        if getattr(args, "target_volatilities", None)
        else DEFAULT_TARGET_VOLATILITIES
    )
    lookbacks = (
        tuple(int(w) for w in args.lookback_windows)
        if getattr(args, "lookback_windows", None)
        else DEFAULT_LOOKBACK_WINDOWS
    )
    vt_freqs = (
        tuple(args.vt_frequencies)
        if getattr(args, "vt_frequencies", None)
        else DEFAULT_VT_FREQUENCIES
    )
    return run_volatility_targeting_study(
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
        leverage_multiple=args.leverage_multiple,
        target_volatilities=target_vols,
        lookback_windows=lookbacks,
        rebalance_frequencies=vt_freqs,
        rebalance_timing=args.rebalance_timing,
        rebalance_tolerance=args.rebalance_tolerance,
        signal_split_mode=args.signal_split_mode,
        start=args.start,
        end=args.end,
        research_start=args.research_start,
        research_end=args.research_end,
        output_dir=args.output,
        price_column=args.price_column,
        execution_price_column=args.execution_price_column,
        initial_capital=args.initial_capital,
        contribution_amount=args.contribution_amount,
        contribution_day=args.contribution_day,
        non_trading_day_rule=args.non_trading_day_rule,
        buy_fee_bps=(
            args.buy_fee_bps if args.buy_fee_bps is not None else args.fee_bps
        ),
        sell_fee_bps=(
            args.sell_fee_bps if args.sell_fee_bps is not None else args.fee_bps
        ),
        min_fee=args.min_fee,
        sell_tax_bps=args.sell_tax_bps,
        slippage_bps=args.slippage_bps,
        dividend_mode=args.dividend_mode,
        apply_splits=args.apply_splits,
        currency=args.currency,
        timezone=args.timezone,
        risk_free_rate=args.risk_free_rate,
        dataset_id=args.dataset_id or "market-data-daily",
        command=command,
        adjustment_semantics=args.adjustment_semantics,
        calendar=args.calendar,
        calendar_sha256=args.calendar_sha256,
        calendar_mode=args.calendar_mode,
        corporate_actions=args.corporate_actions,
        corporate_actions_sha256=args.corporate_actions_sha256,
    )
