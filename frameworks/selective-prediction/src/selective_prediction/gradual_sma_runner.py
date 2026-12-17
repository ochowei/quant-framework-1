"""Reproducible runner for gradual SMA allocation research studies (SP-064)."""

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
from .gradual_sma import (
    GRADUAL_SMA_POLICY_MODES,
    GRADUAL_SMA_REBALANCE_FREQUENCIES,
    GRADUAL_SMA_REBALANCE_TIMINGS,
    GradualSMAConfig,
    GradualSMAStrategy,
)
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

DEFAULT_SMA_PAIRS: tuple[tuple[int, int], ...] = ((10, 250), (20, 200))
DEFAULT_BANDWIDTHS: tuple[float, ...] = (0.02, 0.05, 0.10)
DEFAULT_POLICY_MODES: tuple[str, ...] = GRADUAL_SMA_POLICY_MODES
DEFAULT_GSA_FREQUENCIES: tuple[str, ...] = GRADUAL_SMA_REBALANCE_FREQUENCIES


def _validate_gsa_matrix(
    sma_pairs: Sequence[tuple[int, int]],
    bandwidths: Sequence[float],
    policy_modes: Sequence[str],
    rebalance_frequencies: Sequence[str],
) -> tuple[
    tuple[tuple[int, int], ...],
    tuple[float, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    if not sma_pairs:
        raise ContractValidationError("sma_pairs must be non-empty")
    if not bandwidths:
        raise ContractValidationError("bandwidths must be non-empty")
    if not policy_modes:
        raise ContractValidationError("policy_modes must be non-empty")
    if not rebalance_frequencies:
        raise ContractValidationError("rebalance_frequencies must be non-empty")

    norm_pairs: list[tuple[int, int]] = []
    for raw_pair in sma_pairs:
        if len(raw_pair) != 2:
            raise ContractValidationError(f"invalid sma_pair {raw_pair!r}")
        fast, slow = int(raw_pair[0]), int(raw_pair[1])
        if fast < 1 or slow <= fast:
            raise ContractValidationError(
                f"require 1 <= fast < slow, got ({fast}, {slow})"
            )
        if (fast, slow) not in norm_pairs:
            norm_pairs.append((fast, slow))

    norm_bws: list[float] = []
    for raw_b in bandwidths:
        b = float(raw_b)
        if b <= 0.0:
            raise ContractValidationError(f"bandwidth must be positive: {b}")
        if b not in norm_bws:
            norm_bws.append(b)

    norm_policies: list[str] = []
    for pol in policy_modes:
        if pol not in GRADUAL_SMA_POLICY_MODES:
            raise ContractValidationError(
                f"unsupported policy_mode {pol!r}; expected {GRADUAL_SMA_POLICY_MODES}"
            )
        if pol not in norm_policies:
            norm_policies.append(pol)

    norm_freqs: list[str] = []
    for freq in rebalance_frequencies:
        if freq not in GRADUAL_SMA_REBALANCE_FREQUENCIES:
            raise ContractValidationError(
                f"unsupported rebalance_frequency {freq!r}; expected {GRADUAL_SMA_REBALANCE_FREQUENCIES}"
            )
        if freq not in norm_freqs:
            norm_freqs.append(freq)

    return (
        tuple(norm_pairs),
        tuple(norm_bws),
        tuple(norm_policies),
        tuple(norm_freqs),
    )


def compute_gradual_sma_parameter_hash(
    *,
    base_instrument: str,
    leveraged_instrument: str,
    leverage_multiple: float,
    sma_pairs: Sequence[tuple[int, int]],
    bandwidths: Sequence[float],
    policy_modes: Sequence[str],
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
    signal_split_mode: str = "legacy",
    initial_fallback_exposure: float = 1.0,
    adjustment_semantics: str | None = None,
    calendar_mode: str | None = None,
    calendar_sha256: str | None = None,
    timezone: str = "America/New_York",
    corporate_actions_sha256: str | None = None,
) -> str:
    """Compute canonical SHA-256 digest of all gradual-SMA study parameters."""
    norm_pairs, norm_bws, norm_policies, norm_freqs = _validate_gsa_matrix(
        sma_pairs, bandwidths, policy_modes, rebalance_frequencies
    )
    if rebalance_timing not in GRADUAL_SMA_REBALANCE_TIMINGS:
        raise ContractValidationError(f"invalid rebalance_timing {rebalance_timing!r}")
    payload: dict[str, Any] = {
        "strategy": "gradual_sma",
        "signal_instrument": signal_instrument or base_instrument,
        "base_instrument": base_instrument,
        "leveraged_instrument": leveraged_instrument,
        "leverage_multiple": float(leverage_multiple),
        "sma_pairs": [[f, s] for f, s in norm_pairs],
        "bandwidths": [float(b) for b in norm_bws],
        "policy_modes": list(norm_policies),
        "rebalance_frequencies": list(norm_freqs),
        "rebalance_timing": rebalance_timing,
        "rebalance_tolerance": float(rebalance_tolerance),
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


def _gsa_strategy_label(
    policy_mode: str,
    fast_window: int,
    slow_window: int,
    bandwidth: float,
    frequency: str,
) -> str:
    prefix = "gsa" if policy_mode == "gradual" else "disc"
    bw_pct = round(bandwidth * 100)
    return f"{prefix}_{fast_window}_{slow_window}_b{bw_pct}_{frequency}"


def _slice_gsa_diagnostics(
    batch: PortfolioResultBatch,
    *,
    base_instrument: str,
    leveraged_instrument: str,
    leverage_multiple: float,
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
            "mean_candidate_target_nominal_exposure": None,
            "mean_active_target_nominal_exposure": None,
            "mean_allocatable_target_nominal_exposure": None,
            "mean_actual_nominal_exposure": None,
            "max_actual_nominal_exposure": None,
            "exposure_deviation_vs_active": None,
            "exposure_deviation_vs_candidate": None,
            "retained_dividend_cash_ratio": None,
            "clipped_ratio": None,
            "fallback_ratio": None,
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

    mean_cand = (
        sum(candidate_nominals) / len(candidate_nominals)
        if candidate_nominals
        else None
    )
    mean_active = (
        sum(active_nominals) / len(active_nominals) if active_nominals else None
    )
    mean_alloc_target = (
        sum(alloc_target_nominals) / len(alloc_target_nominals)
        if alloc_target_nominals
        else None
    )
    mean_actual = sum(actual_nominals) / len(actual_nominals)
    return {
        "mean_target_nominal_exposure": mean_cand,
        "mean_candidate_target_nominal_exposure": mean_cand,
        "mean_active_target_nominal_exposure": mean_active,
        "mean_allocatable_target_nominal_exposure": mean_alloc_target,
        "mean_actual_nominal_exposure": mean_actual,
        "max_actual_nominal_exposure": max(actual_nominals),
        "exposure_deviation_vs_active": (
            mean_actual - mean_active if mean_active is not None else None
        ),
        "exposure_deviation_vs_candidate": (
            mean_actual - mean_cand if mean_cand is not None else None
        ),
        "retained_dividend_cash_ratio": ret_div_ratio,
        "clipped_ratio": clipped_count / n,
        "fallback_ratio": fallback_count / n,
        "replaced_pending_count": replaced_count,
    }


def _to_json_dict(obj: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in obj.items()}


def run_gradual_sma_study(
    *,
    signal_prices: Path,
    signal_manifest: Path,
    signal_member: str | None,
    signal_instrument: str,
    base_prices: Path,
    base_manifest: Path,
    base_member: str | None,
    base_instrument: str,
    leveraged_prices: Path,
    leveraged_manifest: Path,
    leveraged_member: str | None,
    leveraged_instrument: str,
    leverage_multiple: float,
    sma_pairs: Sequence[tuple[int, int]] = DEFAULT_SMA_PAIRS,
    bandwidths: Sequence[float] = DEFAULT_BANDWIDTHS,
    policy_modes: Sequence[str] = DEFAULT_POLICY_MODES,
    rebalance_frequencies: Sequence[str] = DEFAULT_GSA_FREQUENCIES,
    rebalance_timing: str = "auto",
    rebalance_tolerance: float = 0.0,
    initial_capital: float = 100000.0,
    contribution_amount: float = 10000.0,
    contribution_day: int = 1,
    non_trading_day_rule: str = "next_trading_day",
    buy_fee_bps: float = 0.0,
    sell_fee_bps: float = 0.0,
    min_fee: float = 0.0,
    sell_tax_bps: float = 0.0,
    slippage_bps: float = 0.0,
    dividend_mode: str = "cash",
    apply_splits: bool = False,
    price_column: str = "Close",
    execution_price_column: str = "Open",
    dataset_id: str | None = None,
    currency: str = "USD",
    timezone: str = "America/New_York",
    adjustment_semantics: str | None = None,
    signal_split_mode: str = "legacy",
    initial_fallback_exposure: float = 1.0,
    calendar_path: Path | None = None,
    calendar_sha256: str | None = None,
    calendar_mode: str | None = None,
    corporate_actions_path: Path | None = None,
    corporate_actions_sha256: str | None = None,
    research_start: date | None = None,
    research_end: date | None = None,
    start: date | None = None,
    end: date | None = None,
    output_dir: Path,
) -> dict[str, Any]:
    """Execute Gradual SMA Allocation matrix and baseline comparisons."""
    norm_pairs, norm_bws, norm_policies, norm_freqs = _validate_gsa_matrix(
        sma_pairs, bandwidths, policy_modes, rebalance_frequencies
    )
    if leverage_multiple <= 1.0:
        raise ContractValidationError("leverage_multiple must be > 1.0")
    if start is None or end is None:
        raise ContractValidationError("start and end dates are required")
    if start > end:
        raise ContractValidationError("start must not follow end")
    if (research_start is None) != (research_end is None):
        raise ContractValidationError(
            "research_start and research_end must be provided together"
        )
    if (
        research_start is not None
        and research_end is not None
        and (research_start > research_end or research_end >= start)
    ):
        raise ContractValidationError(
            "require research_start <= research_end < OOS start"
        )

    if calendar_mode is None:
        calendar_mode = "explicit" if calendar_path is not None else "observed_union"
    if calendar_mode == "explicit" and (
        calendar_path is None or calendar_sha256 is None
    ):
        raise ContractValidationError(
            "explicit calendar_mode requires calendar_path and calendar_sha256"
        )

    sim_start = research_start if research_start is not None else start
    include_actions = dividend_mode != "none" or apply_splits
    is_raw = adjustment_semantics == "unadjusted_close"

    sig_loader = SnapshotDataInput(signal_manifest, dataset_id=dataset_id)
    sig_close = sig_loader.load(
        signal_prices,
        member=signal_member,
        instrument=signal_instrument,
        price_field=price_column,
        include_actions=False,
        price_unit=currency,
        adjustment_semantics=adjustment_semantics,
    )
    base_loader = SnapshotDataInput(base_manifest, dataset_id=dataset_id)
    base_close = base_loader.load(
        base_prices,
        member=base_member,
        instrument=base_instrument,
        price_field=price_column,
        include_actions=include_actions,
        price_unit=currency,
        adjustment_semantics=adjustment_semantics,
        require_split_actions=apply_splits and is_raw,
        require_dividend_actions=dividend_mode != "none",
    )
    base_open = base_loader.load(
        base_prices,
        member=base_member,
        instrument=base_instrument,
        price_field=execution_price_column,
        include_actions=False,
        price_unit=currency,
        adjustment_semantics=adjustment_semantics,
    )
    lev_loader = SnapshotDataInput(leveraged_manifest, dataset_id=dataset_id)
    lev_close = lev_loader.load(
        leveraged_prices,
        member=leveraged_member,
        instrument=leveraged_instrument,
        price_field=price_column,
        include_actions=include_actions,
        price_unit=currency,
        adjustment_semantics=adjustment_semantics,
        require_split_actions=apply_splits and is_raw,
        require_dividend_actions=dividend_mode != "none",
    )
    lev_open = lev_loader.load(
        leveraged_prices,
        member=leveraged_member,
        instrument=leveraged_instrument,
        price_field=execution_price_column,
        include_actions=False,
        price_unit=currency,
        adjustment_semantics=adjustment_semantics,
    )

    if corporate_actions_path is not None:
        ext_actions = _load_corporate_actions(
            corporate_actions_path, corporate_actions_sha256
        )

        def _attach_actions(md: MarketData) -> MarketData:
            by_d = ext_actions.get(md.instrument, {})
            new_obs = tuple(
                replace(obs, corporate_actions=by_d.get(obs.session_date, ()))
                for obs in md.observations
            )
            return replace(md, observations=new_obs)

        base_close = _attach_actions(base_close)
        lev_close = _attach_actions(lev_close)

    if calendar_mode == "explicit" and calendar_path is not None:
        cal_dates = _sessions(calendar_path, sim_start, end, calendar_sha256)
        cal_id = calendar_path.stem
    else:
        observed_dates = sorted(
            {
                obs.session_date
                for md in (base_close, lev_close)
                for obs in md.observations
                if sim_start <= obs.session_date <= end
            }
        )
        cal_dates = tuple(observed_dates)
        cal_id = "observed-union"

    if len(cal_dates) < 2:
        raise ContractValidationError("study calendar must contain at least 2 sessions")

    pmd = PortfolioMarketData(
        portfolio_id=f"gsa-{base_instrument}-{leveraged_instrument}".lower(),
        assets={base_instrument: base_close, leveraged_instrument: lev_close},
        execution_prices={base_instrument: base_open, leveraged_instrument: lev_open},
        calendar=cal_dates,
        calendar_id=cal_id,
        currency=currency,
        timezone=timezone,
        periods_per_year=252,
    )
    cutoff = sim_start - timedelta(days=1)
    eval_window = CommonEvaluationWindow(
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

    param_hash = compute_gradual_sma_parameter_hash(
        base_instrument=base_instrument,
        leveraged_instrument=leveraged_instrument,
        leverage_multiple=leverage_multiple,
        sma_pairs=norm_pairs,
        bandwidths=norm_bws,
        policy_modes=norm_policies,
        rebalance_frequencies=norm_freqs,
        rebalance_timing=rebalance_timing,
        rebalance_tolerance=rebalance_tolerance,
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
        signal_instrument=signal_instrument,
        signal_split_mode=signal_split_mode,
        initial_fallback_exposure=initial_fallback_exposure,
        adjustment_semantics=adjustment_semantics,
        calendar_mode=calendar_mode,
        calendar_sha256=calendar_sha256,
        timezone=timezone,
        corporate_actions_sha256=corporate_actions_sha256,
    )

    batches: dict[str, PortfolioResultBatch] = {}
    meta_by_strategy: dict[str, dict[str, Any]] = {}

    # 1. Baselines: 100/0 base Buy & Hold and 0/100 leveraged Buy & Hold
    bh_base = MultiAssetBuyAndHoldStrategy(
        strategy_id="base_buy_and_hold",
        initial_capital=initial_capital,
        weights={base_instrument: 1.0, leveraged_instrument: 0.0},
        execution_config=exec_cfg,
        cash_flow_schedule=cf_cfg,
    ).run(pmd, eval_window)
    batches["base_buy_and_hold"] = bh_base
    meta_by_strategy["base_buy_and_hold"] = {
        "kind": "baseline",
        "policy_mode": "buy_and_hold",
        "fast_window": None,
        "slow_window": None,
        "bandwidth": None,
        "rebalance_frequency": "none",
    }

    bh_lev = MultiAssetBuyAndHoldStrategy(
        strategy_id="leveraged_buy_and_hold",
        initial_capital=initial_capital,
        weights={base_instrument: 0.0, leveraged_instrument: 1.0},
        execution_config=exec_cfg,
        cash_flow_schedule=cf_cfg,
    ).run(pmd, eval_window)
    batches["leveraged_buy_and_hold"] = bh_lev
    meta_by_strategy["leveraged_buy_and_hold"] = {
        "kind": "baseline",
        "policy_mode": "buy_and_hold",
        "fast_window": None,
        "slow_window": None,
        "bandwidth": None,
        "rebalance_frequency": "none",
    }

    # 2. Gradual & Discrete SMA combinations
    for fast_w, slow_w in norm_pairs:
        for bw in norm_bws:
            for pol in norm_policies:
                for freq in norm_freqs:
                    label = _gsa_strategy_label(pol, fast_w, slow_w, bw, freq)
                    cfg = GradualSMAConfig(
                        signal_instrument=signal_instrument,
                        base_instrument=base_instrument,
                        leveraged_instrument=leveraged_instrument,
                        fast_window=fast_w,
                        slow_window=slow_w,
                        bandwidth=bw,
                        leverage_multiple=leverage_multiple,
                        policy_mode=pol,
                        rebalance_frequency=freq,
                        rebalance_timing=rebalance_timing,
                        rebalance_tolerance=rebalance_tolerance,
                        signal_split_mode=signal_split_mode,
                        initial_fallback_exposure=initial_fallback_exposure,
                    )
                    batch = GradualSMAStrategy(
                        strategy_id=label,
                        initial_capital=initial_capital,
                        allocation_config=cfg,
                        execution_config=exec_cfg,
                        cash_flow_schedule=cf_cfg,
                    ).run(pmd, eval_window, signal_market_data=sig_close)
                    batches[label] = batch
                    meta_by_strategy[label] = {
                        "kind": f"sma_{pol}",
                        "policy_mode": pol,
                        "fast_window": fast_w,
                        "slow_window": slow_w,
                        "bandwidth": bw,
                        "rebalance_frequency": freq,
                    }

    output_dir.mkdir(parents=True, exist_ok=True)
    for label, batch in batches.items():
        eq_rows = [
            {
                "session": snap.session_date.isoformat(),
                "total_equity": snap.total_equity,
                "cash": snap.cash,
                "gross_exposure": snap.gross_exposure,
                "base_actual_weight": snap.positions[base_instrument].actual_weight,
                "leveraged_actual_weight": snap.positions[
                    leveraged_instrument
                ].actual_weight,
                "policy_mode": snap.diagnostics.get("policy_mode"),
                "sma_fast": snap.diagnostics.get("sma_fast"),
                "sma_slow": snap.diagnostics.get("sma_slow"),
                "trend_score": snap.diagnostics.get("trend_score"),
                "candidate_target_nominal_exposure": snap.diagnostics.get(
                    "candidate_target_nominal_exposure"
                ),
                "active_target_nominal_exposure": snap.diagnostics.get(
                    "active_target_nominal_exposure"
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
        _write_equity_csv(output_dir / f"{label}_equity.csv", eq_rows)
        _write_trades_csv(output_dir / f"{label}_trades.csv", batch)

    evaluator = PortfolioEvaluator()
    if research_start is not None and research_end is not None:
        periods: list[tuple[str, date | None, date | None]] = [
            ("research", research_start, research_end),
            ("oos", start, end),
            ("full", research_start, end),
        ]
    else:
        periods = [("full", start, end)]

    periods_out: dict[str, Any] = {}
    csv_rows: list[dict[str, Any]] = []
    for pname, ps, pe in periods:
        p_metrics: dict[str, dict[str, Any]] = {}
        p_comps: dict[str, dict[str, Any]] = {}
        base_batch = batches["base_buy_and_hold"]
        for label, batch in batches.items():
            m_dict = {
                item.name: item.value
                for item in evaluator.evaluate(
                    batch, period_start=ps, period_end=pe
                ).items
            }
            diag = _slice_gsa_diagnostics(
                batch,
                base_instrument=base_instrument,
                leveraged_instrument=leveraged_instrument,
                leverage_multiple=leverage_multiple,
                period_start=ps,
                period_end=pe,
            )
            merged = {**m_dict, **diag}
            p_metrics[label] = merged
            if label != "base_buy_and_hold":
                comp_metrics = evaluator.compare_baseline(
                    batch, base_batch, period_start=ps, period_end=pe
                )
                p_comps[label] = {item.name: item.value for item in comp_metrics.items}
            csv_rows.append(
                {
                    "strategy": label,
                    "period": pname,
                    **meta_by_strategy[label],
                    **merged,
                }
            )
        periods_out[pname] = {
            "window": {
                "start": ps.isoformat() if ps else None,
                "end": pe.isoformat() if pe else None,
            },
            "metrics": p_metrics,
            "comparisons_vs_base": p_comps,
        }

    if csv_rows:
        fieldnames = list(dict.fromkeys(k for r in csv_rows for k in r))
        with (output_dir / "metrics.csv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in csv_rows:
                writer.writerow(r)

    comparison_payload = {
        "parameter_hash": param_hash,
        "periods": periods_out,
    }
    (output_dir / "comparison.json").write_text(
        json.dumps(comparison_payload, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )

    run_payload = {
        "method": "gradual-sma",
        "parameter_hash": param_hash,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "selective_prediction_version": importlib.metadata.version(
            "selective-prediction"
        ),
        "signal_instrument": signal_instrument,
        "base_instrument": base_instrument,
        "leveraged_instrument": leveraged_instrument,
        "leverage_multiple": leverage_multiple,
        "sma_pairs": [list(p) for p in norm_pairs],
        "bandwidths": list(norm_bws),
        "policy_modes": list(norm_policies),
        "rebalance_frequencies": list(norm_freqs),
        "rebalance_timing": rebalance_timing,
        "calendar_mode": calendar_mode,
        "calendar_id": cal_id,
        "snapshots": {
            "signal": sig_close.snapshot_id,
            "base": base_close.snapshot_id,
            "leveraged": lev_close.snapshot_id,
        },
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
    }
    (output_dir / "run.json").write_text(
        json.dumps(run_payload, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return comparison_payload


def _parse_sma_pairs_arg(
    raw_pairs: Sequence[str] | None,
) -> tuple[tuple[int, int], ...]:
    if not raw_pairs:
        return DEFAULT_SMA_PAIRS
    parsed: list[tuple[int, int]] = []
    for item in raw_pairs:
        parts = str(item).replace(":", "/").split("/")
        if len(parts) != 2:
            raise ContractValidationError(
                f"invalid SMA pair {item!r}; expected 'FAST/SLOW'"
            )
        parsed.append((int(parts[0]), int(parts[1])))
    return tuple(parsed)


def run_from_cli_args(
    args: Any, *, command: Sequence[str] | None = None
) -> dict[str, Any]:
    """Execute gradual-sma study from parsed CLI arguments."""
    del command
    buy_fee = args.buy_fee_bps if args.buy_fee_bps is not None else args.fee_bps
    sell_fee = args.sell_fee_bps if args.sell_fee_bps is not None else args.fee_bps
    sma_pairs = _parse_sma_pairs_arg(getattr(args, "gsa_sma_pairs", None))
    bandwidths = (
        tuple(float(b) for b in args.gsa_bandwidths)
        if getattr(args, "gsa_bandwidths", None)
        else DEFAULT_BANDWIDTHS
    )
    policy_modes = (
        tuple(args.gsa_policies)
        if getattr(args, "gsa_policies", None)
        else DEFAULT_POLICY_MODES
    )
    frequencies = (
        tuple(args.gsa_frequencies)
        if getattr(args, "gsa_frequencies", None)
        else DEFAULT_GSA_FREQUENCIES
    )
    sig_instrument = args.signal_instrument or args.base_instrument
    sig_prices = args.signal_prices or args.base_prices
    sig_manifest = args.signal_manifest or args.base_manifest
    sig_member = args.signal_member or args.base_member or f"etfs/{sig_instrument}.csv"
    base_member = args.base_member or f"etfs/{args.base_instrument}.csv"
    lev_member = args.leveraged_member or f"etfs/{args.leveraged_instrument}.csv"
    payload = run_gradual_sma_study(
        signal_prices=sig_prices,
        signal_manifest=sig_manifest,
        signal_member=sig_member,
        signal_instrument=sig_instrument,
        base_prices=args.base_prices,
        base_manifest=args.base_manifest,
        base_member=base_member,
        base_instrument=args.base_instrument,
        leveraged_prices=args.leveraged_prices,
        leveraged_manifest=args.leveraged_manifest,
        leveraged_member=lev_member,
        leveraged_instrument=args.leveraged_instrument,
        leverage_multiple=float(args.leverage_multiple),
        sma_pairs=sma_pairs,
        bandwidths=bandwidths,
        policy_modes=policy_modes,
        rebalance_frequencies=frequencies,
        rebalance_timing=args.rebalance_timing,
        rebalance_tolerance=float(args.rebalance_tolerance),
        initial_capital=float(args.initial_capital),
        contribution_amount=float(args.contribution_amount),
        contribution_day=int(args.contribution_day),
        non_trading_day_rule=args.non_trading_day_rule,
        buy_fee_bps=float(buy_fee),
        sell_fee_bps=float(sell_fee),
        min_fee=float(args.min_fee),
        sell_tax_bps=float(args.sell_tax_bps),
        slippage_bps=float(args.slippage_bps),
        dividend_mode=args.dividend_mode,
        apply_splits=bool(args.apply_splits),
        price_column=args.price_column,
        execution_price_column=args.execution_price_column,
        dataset_id=args.dataset_id,
        currency=args.currency,
        timezone=args.timezone,
        adjustment_semantics=args.adjustment_semantics,
        signal_split_mode=args.signal_split_mode,
        calendar_path=args.calendar,
        calendar_sha256=args.calendar_sha256,
        calendar_mode=args.calendar_mode,
        corporate_actions_path=args.corporate_actions,
        corporate_actions_sha256=args.corporate_actions_sha256,
        research_start=args.research_start,
        research_end=args.research_end,
        start=args.start,
        end=args.end,
        output_dir=args.output,
    )
    return {
        "status": "complete",
        "method": "gradual-sma",
        "parameter_hash": payload["parameter_hash"],
        "periods": list(payload["periods"]),
        "output": str(args.output),
    }
