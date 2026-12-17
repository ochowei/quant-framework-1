"""Reproducible runner for periodic fixed-target-weight rebalancing vs Buy and Hold baselines (SP-060)."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import re
import sys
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
    REBALANCE_FREQUENCIES,
    REBALANCE_TIMINGS,
    CashFlowScheduleConfig,
    ExecutionConfig,
    MultiAssetBuyAndHoldStrategy,
    PeriodicRebalanceConfig,
    PeriodicRebalanceStrategy,
    run_independent_static_allocation,
)
from .regime_runner import (
    _load_corporate_actions,
    _write_equity_csv,
    _write_trades_csv,
)

DEFAULT_ALLOCATIONS: tuple[tuple[int, int], ...] = (
    (100, 0),
    (75, 25),
    (50, 50),
    (25, 75),
    (0, 100),
)
DEFAULT_FREQUENCIES: tuple[str, ...] = REBALANCE_FREQUENCIES


def _parse_allocation_token(token: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d{1,3})/(\d{1,3})", token.strip())
    if not match:
        raise ContractValidationError(
            f"invalid allocation {token!r}; expected BASE/LEVERAGED percentages like 75/25"
        )
    base_pct, lev_pct = int(match.group(1)), int(match.group(2))
    if base_pct < 0 or lev_pct < 0 or base_pct + lev_pct != 100:
        raise ContractValidationError(
            f"allocation {token!r} percentages must be nonnegative and sum to 100"
        )
    return base_pct, lev_pct


def _validate_matrix(
    allocations: Sequence[tuple[int, int]],
    frequencies: Sequence[str],
) -> tuple[tuple[tuple[int, int], ...], tuple[str, ...]]:
    if not allocations:
        raise ContractValidationError("allocations must be non-empty")
    if not frequencies:
        raise ContractValidationError("frequencies must be non-empty")
    norm_allocs: list[tuple[int, int]] = []
    for pair in allocations:
        if len(pair) != 2:
            raise ContractValidationError(
                "each allocation must be a (base_pct, lev_pct) pair"
            )
        b, l = int(pair[0]), int(pair[1])
        if b < 0 or l < 0 or b + l != 100:
            raise ContractValidationError(
                f"invalid allocation ({b}, {l}); must be nonnegative and sum to 100"
            )
        if (b, l) not in norm_allocs:
            norm_allocs.append((b, l))
    norm_freqs: list[str] = []
    for freq in frequencies:
        if freq not in REBALANCE_FREQUENCIES:
            raise ContractValidationError(f"unsupported rebalance frequency {freq!r}")
        if freq not in norm_freqs:
            norm_freqs.append(freq)
    return tuple(norm_allocs), tuple(norm_freqs)


def compute_periodic_rebalance_parameter_hash(
    *,
    base_instrument: str,
    leveraged_instrument: str,
    allocations: Sequence[tuple[int, int]],
    frequencies: Sequence[str],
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
    adjustment_semantics: str | None = None,
    calendar_mode: str | None = None,
    calendar_sha256: str | None = None,
    timezone: str = "America/New_York",
    corporate_actions_sha256: str | None = None,
) -> str:
    """Compute canonical SHA-256 digest of all periodic-rebalance study parameters."""
    norm_allocs, norm_freqs = _validate_matrix(allocations, frequencies)
    if rebalance_timing not in REBALANCE_TIMINGS:
        raise ContractValidationError(f"invalid rebalance_timing {rebalance_timing!r}")
    payload: dict[str, Any] = {
        "base_instrument": base_instrument,
        "leveraged_instrument": leveraged_instrument,
        "allocations": [[b, l] for b, l in norm_allocs],
        "frequencies": list(norm_freqs),
        "rebalance_timing": rebalance_timing,
        "rebalance_tolerance": float(rebalance_tolerance),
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


def run_periodic_rebalance_study(
    *,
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
    base_member: str | None = None,
    leveraged_member: str | None = None,
    allocations: Sequence[tuple[int, int]] = DEFAULT_ALLOCATIONS,
    frequencies: Sequence[str] = DEFAULT_FREQUENCIES,
    rebalance_timing: str = "auto",
    rebalance_tolerance: float = 0.0,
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
    """Run periodic fixed-target-weight rebalancing matrix vs independent-sleeve None baselines."""
    if base_instrument == leveraged_instrument:
        raise ContractValidationError(
            "periodic rebalance comparison requires distinct base and leveraged instruments"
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
                f"research_end {research_end.isoformat()} must strictly precede "
                f"OOS start {start.isoformat()} (windows must not overlap)"
            )
    if output_dir.exists():
        raise ContractValidationError(f"Output directory already exists: {output_dir}")

    norm_allocs, norm_freqs = _validate_matrix(allocations, frequencies)
    actions_by_instrument, action_provenance = _load_corporate_actions(
        corporate_actions,
        corporate_actions_sha256,
        {base_instrument, leveraged_instrument},
    )
    resolved_calendar_mode = "explicit" if calendar is not None else calendar_mode
    param_hash = compute_periodic_rebalance_parameter_hash(
        base_instrument=base_instrument,
        leveraged_instrument=leveraged_instrument,
        allocations=norm_allocs,
        frequencies=norm_freqs,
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
        adjustment_semantics=adjustment_semantics,
        calendar_mode=resolved_calendar_mode,
        calendar_sha256=calendar_sha256,
        timezone=timezone,
        corporate_actions_sha256=(
            action_provenance["sha256"] if action_provenance is not None else None
        ),
    )

    include_actions = dividend_mode != "none" or apply_splits
    specs = [
        (base_instrument, base_prices, base_manifest, base_member),
        (leveraged_instrument, leveraged_prices, leveraged_manifest, leveraged_member),
    ]
    assets: dict[str, MarketData] = {}
    exec_assets: dict[str, MarketData] = {}
    for inst, p_path, m_path, mem in specs:
        loader = SnapshotDataInput(m_path, dataset_id=dataset_id)
        assets[inst] = loader.load(
            p_path,
            instrument=inst,
            price_field=price_column,
            member=mem,
            include_actions=include_actions,
            price_unit=currency,
            adjustment_semantics=adjustment_semantics,
            require_split_actions=apply_splits,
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
                adjustment_semantics=adjustment_semantics,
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
        calendar_dates = tuple(d for d in sessions if sim_start <= d <= end)
    elif calendar_mode == "observed_union" and calendar_sha256 is None:
        observed = {
            obs.session_date
            for series in assets.values()
            for obs in series.observations
        }
        calendar_dates = tuple(sorted(d for d in observed if sim_start <= d <= end))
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
    if not calendar_dates:
        raise ContractValidationError(
            "no common trading sessions fall within [start, end]"
        )

    session_set = set(calendar_dates)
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
            d for d in calendar_dates if research_start <= d <= research_end
        )
        oos_sessions = tuple(d for d in calendar_dates if start <= d <= end)
        gap_sessions = tuple(d for d in calendar_dates if research_end < d < start)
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
        portfolio_id=f"periodic-{base_instrument}-{leveraged_instrument}".lower(),
        assets=assets,
        execution_prices=exec_assets if exec_assets else None,
        calendar=calendar_dates,
        calendar_id=calendar_id,
        timezone=timezone,
        currency=currency,
        periods_per_year=periods_per_year,
    )
    cutoff = sim_start - timedelta(days=1)
    window = CommonEvaluationWindow(
        start=calendar_dates[0],
        end=calendar_dates[-1],
        training_cutoffs={inst: cutoff for inst in assets},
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

    results: dict[str, PortfolioResultBatch] = {}
    matrix_meta: dict[str, dict[str, Any]] = {}
    for base_pct, lev_pct in norm_allocs:
        alloc_label = f"{base_pct}/{lev_pct}"
        base_w = base_pct / 100.0
        lev_w = lev_pct / 100.0
        if base_pct == 100 and lev_pct == 0:
            if "none" in norm_freqs:
                key = "base_buy_and_hold"
                results[key] = MultiAssetBuyAndHoldStrategy(
                    strategy_id=f"buy_and_hold_{base_instrument.lower()}",
                    initial_capital=initial_capital,
                    weights={base_instrument: 1.0},
                    cash_flow_schedule=cf_cfg,
                    execution_config=exec_cfg,
                ).run(pmd, window)
                matrix_meta[key] = {
                    "allocation": alloc_label,
                    "base_weight": 1.0,
                    "leveraged_weight": 0.0,
                    "rebalance_frequency": "none",
                    "same_allocation_none": key,
                }
            continue
        if base_pct == 0 and lev_pct == 100:
            if "none" in norm_freqs:
                key = "leveraged_buy_and_hold"
                results[key] = MultiAssetBuyAndHoldStrategy(
                    strategy_id=f"buy_and_hold_{leveraged_instrument.lower()}",
                    initial_capital=initial_capital,
                    weights={leveraged_instrument: 1.0},
                    cash_flow_schedule=cf_cfg,
                    execution_config=exec_cfg,
                ).run(pmd, window)
                matrix_meta[key] = {
                    "allocation": alloc_label,
                    "base_weight": 0.0,
                    "leveraged_weight": 1.0,
                    "rebalance_frequency": "none",
                    "same_allocation_none": key,
                }
            continue

        none_key = f"static_{base_pct}_{lev_pct}_buy_and_hold"
        weights = {base_instrument: base_w, leveraged_instrument: lev_w}
        for freq in norm_freqs:
            if freq == "none":
                results[none_key] = run_independent_static_allocation(
                    none_key,
                    weights,
                    pmd,
                    window,
                    initial_capital,
                    cf_cfg,
                    exec_cfg,
                )
                matrix_meta[none_key] = {
                    "allocation": alloc_label,
                    "base_weight": base_w,
                    "leveraged_weight": lev_w,
                    "rebalance_frequency": "none",
                    "same_allocation_none": none_key,
                }
            else:
                key = f"static_{base_pct}_{lev_pct}_{freq}"
                cfg = PeriodicRebalanceConfig(
                    target_weights=weights,
                    rebalance_frequency=freq,
                    max_gross_exposure=1.0,
                    rebalance_tolerance=rebalance_tolerance,
                    rebalance_timing=rebalance_timing,
                )
                results[key] = PeriodicRebalanceStrategy(
                    strategy_id=key,
                    initial_capital=initial_capital,
                    allocation_config=cfg,
                    execution_config=exec_cfg,
                    cash_flow_schedule=cf_cfg,
                ).run(pmd, window)
                matrix_meta[key] = {
                    "allocation": alloc_label,
                    "base_weight": base_w,
                    "leveraged_weight": lev_w,
                    "rebalance_frequency": freq,
                    "same_allocation_none": none_key,
                }

    if not results:
        raise ContractValidationError(
            "no strategies matched requested allocations/frequencies"
        )

    evaluator = PortfolioEvaluator(risk_free_rate=risk_free_rate)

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
        comparisons_vs_base: dict[str, dict[str, Any]] = {}
        comparisons_vs_same_none: dict[str, dict[str, Any]] = {}
        for name, res in results.items():
            if "base_buy_and_hold" in results:
                comparisons_vs_base[name] = {
                    m.name: m.value
                    for m in evaluator.compare_baseline(
                        res,
                        results["base_buy_and_hold"],
                        period_start=eval_start,
                        period_end=eval_end,
                    ).items
                }
            same_none = matrix_meta[name]["same_allocation_none"]
            if same_none in results:
                comparisons_vs_same_none[name] = {
                    m.name: m.value
                    for m in evaluator.compare_baseline(
                        res,
                        results[same_none],
                        period_start=eval_start,
                        period_end=eval_end,
                    ).items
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
            "comparisons_vs_base": comparisons_vs_base,
            "comparisons_vs_same_allocation_none": comparisons_vs_same_none,
        }

    full_block = _build_period_block(
        period_type="full_simulation",
        req_start=sim_start,
        req_end=end,
        eval_start=None,
        eval_end=None,
        actual_sessions=calendar_dates,
        prior_session=None,
    )
    periods_out: dict[str, Any] = {}
    gap_window: dict[str, Any] | None = None
    if research_start is not None and research_end is not None:
        oos_prior_candidates = [d for d in calendar_dates if d < oos_sessions[0]]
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

    output_dir.mkdir(parents=True, exist_ok=False)
    for name, res in results.items():
        curve = evaluator.equity_curve(res)
        for row, snapshot in zip(curve, res.snapshots, strict=True):
            diag = snapshot.diagnostics or {}
            row["base_actual_weight"] = (
                snapshot.positions[base_instrument].actual_weight
                if base_instrument in snapshot.positions
                else 0.0
            )
            row["leveraged_actual_weight"] = (
                snapshot.positions[leveraged_instrument].actual_weight
                if leveraged_instrument in snapshot.positions
                else 0.0
            )
            row["retained_dividend_cash"] = diag.get("retained_dividend_cash", 0.0)
            row["pending_inflow_cash"] = diag.get("pending_inflow_cash", 0.0)
            row["tradable_cash"] = diag.get("tradable_cash", snapshot.cash)
            row["allocatable_equity"] = diag.get(
                "allocatable_equity", snapshot.total_equity
            )
            row["valuation"] = json.dumps(diag.get("valuation", {}), sort_keys=True)
        _write_equity_csv(output_dir / f"{name}_equity.csv", curve)
        _write_trades_csv(output_dir / f"{name}_trades.csv", res)

    resolved_timing_effective = (
        (
            "causal_period_boundary"
            if calendar_id == "observed-union"
            else "period_end_close"
        )
        if rebalance_timing == "auto"
        else rebalance_timing
    )

    comparison_payload: dict[str, Any] = {
        "portfolio_id": pmd.portfolio_id,
        "study_mode": (
            "fixed_parameter_research_carryover"
            if research_start is not None
            else "fixed_parameter_backtest"
        ),
        "rebalance_timing_requested": rebalance_timing,
        "rebalance_timing_effective": resolved_timing_effective,
        "window": {
            "start": calendar_dates[0].isoformat(),
            "end": calendar_dates[-1].isoformat(),
        },
        "matrix": matrix_meta,
        "metrics": full_block["metrics"],
        "comparisons_vs_base": full_block["comparisons_vs_base"],
        "comparisons_vs_same_allocation_none": full_block[
            "comparisons_vs_same_allocation_none"
        ],
        "periods": periods_out,
        "gap_window": gap_window,
    }
    (output_dir / "comparison.json").write_text(
        json.dumps(comparison_payload, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )

    run_payload = {
        "mode": "exploration",
        "method": "periodic-rebalance",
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
        "evaluation_window": {"start": start.isoformat(), "end": end.isoformat()},
        "gap_window": gap_window,
        "full_simulation_window": {
            "start": calendar_dates[0].isoformat(),
            "end": calendar_dates[-1].isoformat(),
        },
        "base_instrument": base_instrument,
        "leveraged_instrument": leveraged_instrument,
        "allocations": [[b, l] for b, l in norm_allocs],
        "frequencies": list(norm_freqs),
        "matrix": matrix_meta,
        "rebalance_timing_requested": rebalance_timing,
        "rebalance_timing_effective": resolved_timing_effective,
        "rebalance_tolerance": rebalance_tolerance,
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
        "adjustment_semantics": adjustment_semantics,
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
    (output_dir / "run.json").write_text(
        json.dumps(run_payload, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return comparison_payload


def run_from_cli_args(
    args: Any, *, command: Sequence[str] | None = None
) -> dict[str, Any]:
    """Execute periodic-rebalance study from parsed CLI arguments."""
    alloc_tokens = getattr(args, "allocations", None)
    allocations = (
        tuple(_parse_allocation_token(tok) for tok in alloc_tokens)
        if alloc_tokens
        else DEFAULT_ALLOCATIONS
    )
    frequencies = tuple(
        getattr(args, "rebalance_frequencies", None) or DEFAULT_FREQUENCIES
    )
    return run_periodic_rebalance_study(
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
        allocations=allocations,
        frequencies=frequencies,
        rebalance_timing=getattr(args, "rebalance_timing", "auto"),
        rebalance_tolerance=getattr(args, "rebalance_tolerance", 0.0),
        price_column=args.price_column,
        execution_price_column=args.execution_price_column,
        initial_capital=args.initial_capital,
        contribution_amount=args.contribution_amount,
        contribution_day=args.contribution_day,
        non_trading_day_rule=args.non_trading_day_rule,
        buy_fee_bps=args.buy_fee_bps if args.buy_fee_bps is not None else args.fee_bps,
        sell_fee_bps=(
            args.sell_fee_bps if args.sell_fee_bps is not None else args.fee_bps
        ),
        min_fee=args.min_fee,
        sell_tax_bps=args.sell_tax_bps,
        slippage_bps=args.slippage_bps,
        dividend_mode=args.dividend_mode,
        apply_splits=args.apply_splits,
        adjustment_semantics=args.adjustment_semantics,
        calendar=args.calendar,
        calendar_sha256=args.calendar_sha256,
        calendar_mode=args.calendar_mode,
        corporate_actions=getattr(args, "corporate_actions", None),
        corporate_actions_sha256=getattr(args, "corporate_actions_sha256", None),
        currency=args.currency,
        timezone=args.timezone,
        risk_free_rate=args.risk_free_rate,
        dataset_id=args.dataset_id or "market-data-daily",
        command=command if command is not None else sys.argv,
    )
