"""Causal volatility estimator and volatility targeting portfolio strategy (SP-061)."""

from __future__ import annotations

import math
import statistics
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from .contracts import (
    ContractValidationError,
    CorporateActionEvent,
    MarketData,
    PredictionBatch,
)
from .portfolio_contracts import (
    CommonEvaluationWindow,
    PortfolioDecision,
    PortfolioMarketData,
    PortfolioResultBatch,
    PortfolioSnapshot,
    PortfolioTrade,
    PositionState,
    align_portfolio_sessions,
)
from .portfolio_strategy import (
    CashFlowScheduleConfig,
    ExecutionConfig,
    _equity_from_state,
    _execute_target_weight_rebalance,
    _OpenPosition,
    _resolve_contribution_dates,
    _validate_accounting_semantics,
    _validate_action_availability,
)

VOLATILITY_REBALANCE_FREQUENCIES = ("weekly", "monthly")
VOLATILITY_REBALANCE_TIMINGS = (
    "auto",
    "period_end_close",
    "causal_period_boundary",
)


def _finite(value: float, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractValidationError(f"{field} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ContractValidationError(f"{field} must be finite")
    return result


def _vt_period_key(day: date, frequency: str) -> tuple[int, int]:
    if frequency == "weekly":
        iso = day.isocalendar()
        return (iso.year, iso.week)
    if frequency == "monthly":
        return (day.year, day.month)
    raise ContractValidationError(f"unsupported rebalance_frequency {frequency!r}")


def compute_target_weights_from_exposure(
    exposure: float,
    *,
    base_instrument: str,
    leveraged_instrument: str,
    leverage_multiple: float,
) -> dict[str, float]:
    """Map target nominal exposure E in [0, k] to (base_weight, leveraged_weight)."""
    e_val = _finite(exposure, "exposure")
    k_val = _finite(leverage_multiple, "leverage_multiple")
    if k_val <= 1.0:
        raise ContractValidationError("leverage_multiple must be > 1.0")
    if e_val < -1e-12 or e_val > k_val + 1e-12:
        raise ContractValidationError(f"exposure {e_val} must be within [0, {k_val}]")
    e_clamped = min(max(e_val, 0.0), k_val)
    if e_clamped <= 1.0:
        return {base_instrument: e_clamped, leveraged_instrument: 0.0}
    w_lev = (e_clamped - 1.0) / (k_val - 1.0)
    w_base = (k_val - e_clamped) / (k_val - 1.0)
    return {base_instrument: w_base, leveraged_instrument: w_lev}


@dataclass(frozen=True, slots=True)
class VolatilityObservation:
    """Causal volatility estimate and target exposure at one session."""

    session_date: date
    signal_instrument: str
    signal_price: float | None
    daily_return: float | None
    estimated_volatility: float | None
    target_nominal_exposure: float
    raw_target_exposure: float | None
    clipped: bool
    fallback_reason: str | None
    signal_available: bool
    valid_return_count: int


@dataclass(frozen=True, slots=True)
class CausalVolatilityEstimator:
    """Causal rolling sample volatility estimator with split-aware raw-price support."""

    signal_instrument: str
    target_volatility: float
    lookback_window: int
    leverage_multiple: float
    annualization_factor: float = 252.0
    split_mode: str = "legacy"
    initial_fallback_exposure: float = 1.0
    zero_vol_tolerance: float = 1e-12

    def __post_init__(self) -> None:
        if (
            not isinstance(self.signal_instrument, str)
            or not self.signal_instrument.strip()
        ):
            raise ContractValidationError(
                "signal_instrument must be a non-empty string"
            )
        tv = _finite(self.target_volatility, "target_volatility")
        if tv <= 0.0:
            raise ContractValidationError("target_volatility must be positive")
        if (
            isinstance(self.lookback_window, bool)
            or not isinstance(self.lookback_window, int)
            or self.lookback_window < 2
        ):
            raise ContractValidationError(
                "lookback_window must be an integer >= 2 for ddof=1"
            )
        k_val = _finite(self.leverage_multiple, "leverage_multiple")
        if k_val <= 1.0:
            raise ContractValidationError("leverage_multiple must be > 1.0")
        ann = _finite(self.annualization_factor, "annualization_factor")
        if ann <= 0.0:
            raise ContractValidationError("annualization_factor must be positive")
        if self.split_mode not in ("legacy", "raw_split_aware"):
            raise ContractValidationError(
                "split_mode must be 'legacy' or 'raw_split_aware'"
            )
        init_exp = _finite(self.initial_fallback_exposure, "initial_fallback_exposure")
        if init_exp < 0.0 or init_exp > k_val:
            raise ContractValidationError(
                "initial_fallback_exposure must be in [0, leverage_multiple]"
            )
        ztol = _finite(self.zero_vol_tolerance, "zero_vol_tolerance")
        if ztol < 0.0:
            raise ContractValidationError("zero_vol_tolerance must be nonnegative")
        object.__setattr__(self, "target_volatility", tv)
        object.__setattr__(self, "leverage_multiple", k_val)
        object.__setattr__(self, "annualization_factor", ann)
        object.__setattr__(self, "initial_fallback_exposure", init_exp)
        object.__setattr__(self, "zero_vol_tolerance", ztol)

    def estimate_series(
        self,
        market_data: MarketData,
        *,
        session_dates: tuple[date, ...] | None = None,
        corporate_actions_by_date: Mapping[date, tuple[CorporateActionEvent, ...]]
        | None = None,
    ) -> dict[date, VolatilityObservation]:
        """Compute causal daily volatility and target exposure across expected sessions."""
        if market_data.instrument != self.signal_instrument:
            raise ContractValidationError(
                f"signal MarketData instrument {market_data.instrument!r} "
                f"does not match {self.signal_instrument!r}"
            )
        if (
            self.split_mode == "raw_split_aware"
            and market_data.adjustment_semantics
            in (
                "split_adjusted",
                "total_return_proxy",
            )
        ):
            raise ContractValidationError(
                "raw_split_aware volatility estimation cannot be applied to "
                f"already-adjusted series ({market_data.adjustment_semantics})"
            )

        obs_by_date = {obs.session_date: obs for obs in market_data.observations}
        ordered_dates = (
            tuple(session_dates)
            if session_dates is not None
            else tuple(obs.session_date for obs in market_data.observations)
        )
        returns_buf: deque[float] = deque(maxlen=self.lookback_window)
        prev_valid_price: float | None = None
        last_valid_exposure: float = self.initial_fallback_exposure
        ann_sqrt = math.sqrt(self.annualization_factor)
        results: dict[date, VolatilityObservation] = {}

        for day in ordered_dates:
            obs = obs_by_date.get(day)
            # Apply effective split ratio to previous price before computing return
            if self.split_mode == "raw_split_aware" and prev_valid_price is not None:
                split_ratio = 0.0
                if corporate_actions_by_date and day in corporate_actions_by_date:
                    for ev in corporate_actions_by_date[day]:
                        if ev.kind == "split" and ev.value > 0.0:
                            split_ratio = ev.value
                elif obs is not None and abs(obs.split_ratio - 1.0) > 1e-12:
                    split_ratio = obs.split_ratio
                if split_ratio > 0.0 and abs(split_ratio - 1.0) > 1e-12:
                    prev_valid_price = prev_valid_price / split_ratio

            price: float | None = None
            if obs is not None and obs.price is not None:
                raw_p = float(obs.price)
                if math.isfinite(raw_p) and raw_p > 0.0:
                    price = raw_p

            if price is None:
                # Missing or invalid expected-session price: break consecutive price chain and reset return buffer
                prev_valid_price = None
                returns_buf.clear()
                results[day] = VolatilityObservation(
                    session_date=day,
                    signal_instrument=self.signal_instrument,
                    signal_price=None,
                    daily_return=None,
                    estimated_volatility=None,
                    target_nominal_exposure=last_valid_exposure,
                    raw_target_exposure=None,
                    clipped=False,
                    fallback_reason="missing_or_invalid_price",
                    signal_available=False,
                    valid_return_count=len(returns_buf),
                )
                continue

            daily_ret: float | None = None
            if prev_valid_price is not None and prev_valid_price > 0.0:
                daily_ret = price / prev_valid_price - 1.0
                if math.isfinite(daily_ret):
                    returns_buf.append(daily_ret)
                else:
                    daily_ret = None
                    returns_buf.clear()
            prev_valid_price = price

            if len(returns_buf) < self.lookback_window:
                results[day] = VolatilityObservation(
                    session_date=day,
                    signal_instrument=self.signal_instrument,
                    signal_price=price,
                    daily_return=daily_ret,
                    estimated_volatility=None,
                    target_nominal_exposure=last_valid_exposure,
                    raw_target_exposure=None,
                    clipped=False,
                    fallback_reason="warmup",
                    signal_available=True,
                    valid_return_count=len(returns_buf),
                )
                continue

            vol = statistics.stdev(returns_buf) * ann_sqrt
            if not math.isfinite(vol):
                results[day] = VolatilityObservation(
                    session_date=day,
                    signal_instrument=self.signal_instrument,
                    signal_price=price,
                    daily_return=daily_ret,
                    estimated_volatility=None,
                    target_nominal_exposure=last_valid_exposure,
                    raw_target_exposure=None,
                    clipped=False,
                    fallback_reason="non_finite_volatility",
                    signal_available=True,
                    valid_return_count=len(returns_buf),
                )
                continue

            if vol <= self.zero_vol_tolerance:
                results[day] = VolatilityObservation(
                    session_date=day,
                    signal_instrument=self.signal_instrument,
                    signal_price=price,
                    daily_return=daily_ret,
                    estimated_volatility=vol,
                    target_nominal_exposure=last_valid_exposure,
                    raw_target_exposure=None,
                    clipped=False,
                    fallback_reason="zero_volatility",
                    signal_available=True,
                    valid_return_count=len(returns_buf),
                )
                continue

            raw_e = self.target_volatility / vol
            clipped_e = min(max(raw_e, 0.0), self.leverage_multiple)
            is_clipped = abs(clipped_e - raw_e) > 1e-12
            last_valid_exposure = clipped_e
            results[day] = VolatilityObservation(
                session_date=day,
                signal_instrument=self.signal_instrument,
                signal_price=price,
                daily_return=daily_ret,
                estimated_volatility=vol,
                target_nominal_exposure=clipped_e,
                raw_target_exposure=raw_e,
                clipped=is_clipped,
                fallback_reason=None,
                signal_available=True,
                valid_return_count=len(returns_buf),
            )

        return results


@dataclass(frozen=True, slots=True)
class VolatilityTargetingConfig:
    """Configuration for VolatilityTargetingStrategy (SP-061)."""

    signal_instrument: str
    base_instrument: str
    leveraged_instrument: str
    target_volatility: float
    lookback_window: int
    leverage_multiple: float
    rebalance_frequency: str = "monthly"
    rebalance_timing: str = "auto"
    rebalance_tolerance: float = 0.0
    annualization_factor: float = 252.0
    signal_split_mode: str = "legacy"
    initial_fallback_exposure: float = 1.0
    max_gross_exposure: float = 1.0

    def __post_init__(self) -> None:
        for name, val in (
            ("signal_instrument", self.signal_instrument),
            ("base_instrument", self.base_instrument),
            ("leveraged_instrument", self.leveraged_instrument),
        ):
            if not isinstance(val, str) or not val.strip():
                raise ContractValidationError(f"{name} must be a non-empty string")
        if self.base_instrument == self.leveraged_instrument:
            raise ContractValidationError(
                "base_instrument and leveraged_instrument must be distinct"
            )
        if self.rebalance_frequency not in VOLATILITY_REBALANCE_FREQUENCIES:
            raise ContractValidationError(
                f"rebalance_frequency must be one of {VOLATILITY_REBALANCE_FREQUENCIES}"
            )
        if self.rebalance_timing not in VOLATILITY_REBALANCE_TIMINGS:
            raise ContractValidationError(
                f"rebalance_timing must be one of {VOLATILITY_REBALANCE_TIMINGS}"
            )
        tol = _finite(self.rebalance_tolerance, "rebalance_tolerance")
        if tol < 0.0:
            raise ContractValidationError("rebalance_tolerance must be nonnegative")
        mg = _finite(self.max_gross_exposure, "max_gross_exposure")
        if mg <= 0.0 or mg > 1.0 + 1e-9:
            raise ContractValidationError(
                "max_gross_exposure must be in (0, 1.0] for long-only unmargined ETF portfolios"
            )
        # Validate estimator invariants eagerly
        CausalVolatilityEstimator(
            signal_instrument=self.signal_instrument,
            target_volatility=self.target_volatility,
            lookback_window=self.lookback_window,
            leverage_multiple=self.leverage_multiple,
            annualization_factor=self.annualization_factor,
            split_mode=self.signal_split_mode,
            initial_fallback_exposure=self.initial_fallback_exposure,
        )
        object.__setattr__(self, "rebalance_tolerance", tol)
        object.__setattr__(self, "max_gross_exposure", mg)


class VolatilityTargetingStrategy:
    """Multi-asset dynamic exposure strategy targeting annualized volatility (SP-061)."""

    def __init__(
        self,
        *,
        strategy_id: str = "volatility_targeting_strategy",
        initial_capital: float = 100000.0,
        allocation_config: VolatilityTargetingConfig,
        execution_config: ExecutionConfig | None = None,
        cash_flow_schedule: CashFlowScheduleConfig | None = None,
    ) -> None:
        if not isinstance(strategy_id, str) or not strategy_id.strip():
            raise ContractValidationError("strategy_id must be nonempty")
        self.strategy_id = strategy_id
        self.initial_capital = _finite(initial_capital, "initial_capital")
        if self.initial_capital <= 0.0:
            raise ContractValidationError("initial_capital must be positive")
        if not isinstance(allocation_config, VolatilityTargetingConfig):
            raise ContractValidationError(
                "allocation_config must be a VolatilityTargetingConfig"
            )
        self.allocation_config = allocation_config
        self.execution_config = execution_config or ExecutionConfig()
        self.cash_flow_schedule = cash_flow_schedule

    def run(
        self,
        market_data: PortfolioMarketData,
        window: CommonEvaluationWindow,
        predictions: Mapping[str, PredictionBatch] | None = None,
        *,
        signal_market_data: MarketData | None = None,
    ) -> PortfolioResultBatch:
        if predictions:
            raise ContractValidationError(
                "VolatilityTargetingStrategy does not consume PredictionBatch signals"
            )
        cfg = self.allocation_config
        instruments = sorted(market_data.assets)
        if (
            cfg.base_instrument not in market_data.assets
            or cfg.leveraged_instrument not in market_data.assets
        ):
            raise ContractValidationError(
                "market_data must contain both base_instrument and leveraged_instrument"
            )
        if (
            cfg.rebalance_timing == "period_end_close"
            and market_data.calendar_id == "observed-union"
        ):
            raise ContractValidationError(
                "period_end_close rebalance_timing requires an explicit calendar, not observed-union"
            )
        resolved_timing = (
            (
                "causal_period_boundary"
                if market_data.calendar_id == "observed-union"
                else "period_end_close"
            )
            if cfg.rebalance_timing == "auto"
            else cfg.rebalance_timing
        )

        exec_cfg = self.execution_config
        _validate_accounting_semantics(market_data, exec_cfg, window.end)
        aligned = align_portfolio_sessions(
            market_data, window, apply_splits=exec_cfg.apply_splits
        )
        session_dates = tuple(s.session_date for s in aligned)
        contribution_dates = _resolve_contribution_dates(
            session_dates, self.cash_flow_schedule
        )
        contribution_amount = (
            self.cash_flow_schedule.contribution_amount
            if self.cash_flow_schedule is not None
            else 0.0
        )

        estimator = CausalVolatilityEstimator(
            signal_instrument=cfg.signal_instrument,
            target_volatility=cfg.target_volatility,
            lookback_window=cfg.lookback_window,
            leverage_multiple=cfg.leverage_multiple,
            annualization_factor=cfg.annualization_factor,
            split_mode=cfg.signal_split_mode,
            initial_fallback_exposure=cfg.initial_fallback_exposure,
        )

        if signal_market_data is not None:
            # Causal warmup over pre-window dates + evaluation calendar up to window.end
            pre_dates = tuple(
                obs.session_date
                for obs in signal_market_data.observations
                if obs.session_date < window.start
            )
            est_dates = pre_dates + session_dates
            sig_md = signal_market_data
        else:
            sig_md = market_data.assets[cfg.signal_instrument]
            est_dates = session_dates

        corp_actions = {
            s.session_date: s.assets[cfg.base_instrument].corporate_actions
            for s in aligned
            if cfg.signal_instrument == cfg.base_instrument
        }
        vol_series = estimator.estimate_series(
            sig_md,
            session_dates=est_dates,
            corporate_actions_by_date=corp_actions if corp_actions else None,
        )

        active_targets = {inst: 0.0 for inst in instruments}
        init_weights = compute_target_weights_from_exposure(
            cfg.initial_fallback_exposure,
            base_instrument=cfg.base_instrument,
            leveraged_instrument=cfg.leveraged_instrument,
            leverage_multiple=cfg.leverage_multiple,
        )
        active_targets.update(init_weights)

        cash = self.initial_capital
        tradable_cash = self.initial_capital
        retained_dividend_cash = 0.0
        cumulative_invested = self.initial_capital
        positions: dict[str, _OpenPosition] = {}
        entered: set[str] = set()
        pending_inflows: dict[str, list[tuple[date, float]]] = {
            inst: [] for inst in instruments
        }
        pending_targets: dict[str, float] | None = None
        pending_decision_date: date | None = None
        pending_reason: str = ""

        decisions: list[PortfolioDecision] = []
        trades: list[PortfolioTrade] = []
        snapshots: list[PortfolioSnapshot] = []
        trade_seq = 0

        for session_idx, session in enumerate(aligned):
            day = session.session_date
            _validate_action_availability(session.assets, exec_cfg)
            session_turnover_notional = 0.0
            session_cost = 0.0
            session_cf = 0.0
            session_div = 0.0

            # 1. Start-of-session external cash flow
            if day in contribution_dates and contribution_amount > 0.0:
                session_cf = contribution_amount
                cash += session_cf
                tradable_cash += session_cf
                cumulative_invested += session_cf

            # 2. Corporate actions (splits before dividends)
            if exec_cfg.apply_splits:
                for inst, pos in positions.items():
                    for event in session.assets[inst].corporate_actions:
                        if event.kind == "split":
                            pos.quantity *= event.value
                            pos.entry_price /= event.value

            if exec_cfg.dividend_mode != "none":
                for inst, pos in positions.items():
                    for event in session.assets[inst].corporate_actions:
                        if event.kind == "cash_dividend":
                            div_amt = pos.quantity * event.value
                            cash += div_amt
                            session_div += div_amt
                            if exec_cfg.dividend_mode == "cash":
                                retained_dividend_cash += div_amt
                            elif exec_cfg.dividend_mode == "reinvest":
                                tradable_cash += div_amt

            # 3a. Initial capital deployment at initial_fallback_exposure (1x)
            for inst in instruments:
                if inst in entered:
                    continue
                weight = active_targets[inst]
                if weight <= 0.0:
                    entered.add(inst)
                    continue
                state = session.assets[inst]
                if not state.tradable or state.execution_price is None:
                    continue
                cost_cfg = exec_cfg.cost_for(inst)
                gross_budget = self.initial_capital * weight
                notional = min(
                    cost_cfg.max_affordable_buy_notional(gross_budget),
                    cost_cfg.max_affordable_buy_notional(tradable_cash),
                )
                if notional <= 1e-9:
                    entered.add(inst)
                    continue
                fee, tax, slip = cost_cfg.compute_trade_costs(notional, "buy")
                total_spend = notional + fee + tax + slip
                qty = notional / state.execution_price
                cash -= total_spend
                tradable_cash -= total_spend
                if abs(cash) < 1e-9:
                    cash = 0.0
                if abs(tradable_cash) < 1e-9:
                    tradable_cash = 0.0
                positions[inst] = _OpenPosition(
                    instrument=inst,
                    quantity=qty,
                    entry_price=state.execution_price,
                    entry_date=day,
                    collateral=0.0,
                    holding_sessions=1,
                )
                entered.add(inst)
                trade_seq += 1
                trades.append(
                    PortfolioTrade(
                        trade_id=f"{self.strategy_id}:{trade_seq}:{inst}:{day.isoformat()}",
                        portfolio_id=market_data.portfolio_id,
                        strategy_id=self.strategy_id,
                        instrument=inst,
                        decision_date=aligned[0].session_date,
                        execution_date=day,
                        side="buy",
                        quantity_delta=qty,
                        execution_price=state.execution_price,
                        notional=notional,
                        fee_amount=fee,
                        slippage_amount=slip,
                        tax_amount=tax,
                        reason="initial_allocation",
                    )
                )
                session_turnover_notional += notional
                session_cost += fee + tax + slip

            # 3b. Execute pending rebalance OR queued buy-only inflows using active_targets
            deferred = False
            rebalance_handled_today = False
            if pending_targets is not None and pending_decision_date is not None:
                for queue in pending_inflows.values():
                    queue.clear()
                (
                    cash,
                    tradable_cash,
                    trade_seq,
                    rebal_turnover,
                    rebal_cost,
                    deferred,
                ) = _execute_target_weight_rebalance(
                    strategy_id=self.strategy_id,
                    portfolio_id=market_data.portfolio_id,
                    day=day,
                    instruments=instruments,
                    session_assets=session.assets,
                    positions=positions,
                    cash=cash,
                    tradable_cash=tradable_cash,
                    pending_targets=pending_targets,
                    pending_decision_date=pending_decision_date,
                    pending_reason=pending_reason,
                    max_gross_exposure=cfg.max_gross_exposure,
                    rebalance_tolerance=cfg.rebalance_tolerance,
                    exec_cfg=exec_cfg,
                    trade_seq=trade_seq,
                    trades=trades,
                    defer_on_weight_drift=False,
                )
                session_turnover_notional += rebal_turnover
                session_cost += rebal_cost
                rebalance_handled_today = True
                if not deferred:
                    active_targets = dict(pending_targets)
                    pending_targets = None
                    pending_decision_date = None
                    pending_reason = ""
            elif tradable_cash > 1e-9:
                for inst in instruments:
                    state = session.assets[inst]
                    if not state.tradable or state.execution_price is None:
                        continue
                    if not pending_inflows[inst]:
                        continue
                    pending_dec_date, pending_budget = pending_inflows[inst][0]
                    cost_cfg = exec_cfg.cost_for(inst)
                    budget = min(pending_budget, tradable_cash)
                    notional = cost_cfg.max_affordable_buy_notional(budget)
                    if notional <= 1e-9:
                        continue
                    fee, tax, slip = cost_cfg.compute_trade_costs(notional, "buy")
                    total_spend = notional + fee + tax + slip
                    if total_spend > tradable_cash + 1e-9:
                        continue
                    qty = notional / state.execution_price
                    cash -= total_spend
                    tradable_cash -= total_spend
                    if abs(cash) < 1e-9:
                        cash = 0.0
                    if abs(tradable_cash) < 1e-9:
                        tradable_cash = 0.0
                    if inst in positions:
                        pos = positions[inst]
                        total_qty = pos.quantity + qty
                        pos.entry_price = (
                            pos.quantity * pos.entry_price + qty * state.execution_price
                        ) / total_qty
                        pos.quantity = total_qty
                    else:
                        positions[inst] = _OpenPosition(
                            instrument=inst,
                            quantity=qty,
                            entry_price=state.execution_price,
                            entry_date=day,
                            collateral=0.0,
                            holding_sessions=1,
                        )
                    trade_seq += 1
                    trades.append(
                        PortfolioTrade(
                            trade_id=f"{self.strategy_id}:{trade_seq}:{inst}:{day.isoformat()}",
                            portfolio_id=market_data.portfolio_id,
                            strategy_id=self.strategy_id,
                            instrument=inst,
                            decision_date=pending_dec_date,
                            execution_date=day,
                            side="buy",
                            quantity_delta=qty,
                            execution_price=state.execution_price,
                            notional=notional,
                            fee_amount=fee,
                            slippage_amount=slip,
                            tax_amount=tax,
                            reason="cash_flow_buy_only",
                        )
                    )
                    session_turnover_notional += notional
                    session_cost += fee + tax + slip
                    remaining = pending_budget - total_spend
                    if remaining <= 1e-7:
                        pending_inflows[inst].pop(0)
                    else:
                        pending_inflows[inst][0] = (pending_dec_date, remaining)

            # 4. Update holding sessions
            if session_idx > 0:
                for inst, pos in positions.items():
                    if session.assets[inst].tradable and pos.entry_date < day:
                        pos.holding_sessions += 1

            # 5. Mark to market at session close
            total_equity = _equity_from_state(
                cash, positions, session.assets, use_exec=False
            )
            allocatable_equity = max(0.0, total_equity - retained_dividend_cash)
            pos_states: dict[str, PositionState] = {}
            gross_exp = 0.0
            net_exp = 0.0
            alloc_weights: dict[str, float] = {}
            actual_weights: dict[str, float] = {}
            for inst in instruments:
                pos = positions.get(inst)
                val_price = session.assets[inst].valuation_price
                pos_val = (
                    pos.quantity * val_price
                    if pos is not None and val_price is not None
                    else 0.0
                )
                w_actual = pos_val / total_equity if total_equity > 0 else 0.0
                actual_weights[inst] = w_actual
                alloc_weights[inst] = (
                    pos_val / allocatable_equity if allocatable_equity > 0 else 0.0
                )
                gross_exp += abs(w_actual)
                net_exp += w_actual

            actual_nominal_exposure = (
                actual_weights[cfg.base_instrument]
                + cfg.leverage_multiple * actual_weights[cfg.leveraged_instrument]
            )
            retained_div_ratio = (
                retained_dividend_cash / total_equity if total_equity > 0 else 0.0
            )

            # 6. Close-confirmed volatility decision & rebalance schedule
            vol_obs = vol_series[day]
            decision_targets = {inst: 0.0 for inst in instruments}
            decision_targets.update(
                compute_target_weights_from_exposure(
                    vol_obs.target_nominal_exposure,
                    base_instrument=cfg.base_instrument,
                    leveraged_instrument=cfg.leveraged_instrument,
                    leverage_multiple=cfg.leverage_multiple,
                )
            )
            alloc_target_nominal = (
                decision_targets[cfg.base_instrument]
                + cfg.leverage_multiple * decision_targets[cfg.leveraged_instrument]
            )

            if resolved_timing == "period_end_close":
                is_rebalance_day = session_idx + 1 < len(aligned) and _vt_period_key(
                    aligned[session_idx + 1].session_date, cfg.rebalance_frequency
                ) != _vt_period_key(day, cfg.rebalance_frequency)
            else:
                is_rebalance_day = session_idx > 0 and _vt_period_key(
                    day, cfg.rebalance_frequency
                ) != _vt_period_key(
                    aligned[session_idx - 1].session_date, cfg.rebalance_frequency
                )

            deploy_amount = (
                session_cf
                if (
                    self.cash_flow_schedule is None
                    or self.cash_flow_schedule.invest_on_contribution
                )
                else 0.0
            ) + (session_div if exec_cfg.dividend_mode == "reinvest" else 0.0)

            reason_code = "hold_no_rebalance"
            replaced_pending_date: date | None = None
            if is_rebalance_day:
                tol = max(cfg.rebalance_tolerance, 1e-9)
                needs_rebalance = any(
                    abs(decision_targets[inst] - alloc_weights[inst]) > tol
                    for inst in instruments
                ) or (
                    deploy_amount > 0.0
                    and any(w > 0.0 for w in decision_targets.values())
                )
                if pending_targets is not None:
                    # Newer rebalance decision replaces unexecuted pending target
                    replaced_pending_date = pending_decision_date
                    pending_targets = dict(decision_targets)
                    pending_decision_date = day
                    pending_reason = f"volatility_targeting:{cfg.rebalance_frequency}"
                    for queue in pending_inflows.values():
                        queue.clear()
                    reason_code = f"volatility_targeting:{cfg.rebalance_frequency}:replaced_pending"
                elif needs_rebalance:
                    pending_targets = dict(decision_targets)
                    pending_decision_date = day
                    pending_reason = f"volatility_targeting:{cfg.rebalance_frequency}"
                    for queue in pending_inflows.values():
                        queue.clear()
                    reason_code = pending_reason
                elif deferred:
                    reason_code = (
                        f"volatility_targeting:{cfg.rebalance_frequency}:deferred_retry"
                    )
                else:
                    reason_code = f"volatility_targeting:{cfg.rebalance_frequency}:within_tolerance"
            else:
                if (
                    deploy_amount > 0.0
                    and not rebalance_handled_today
                    and any(w > 0.0 for w in active_targets.values())
                ):
                    # Non-rebalance DCA allocates using currently effective active_targets
                    for inst, weight in active_targets.items():
                        if weight > 0.0:
                            pending_inflows[inst].append((day, deploy_amount * weight))
                    reason_code = "cash_inflow_buy_only"
                elif deferred or pending_targets is not None:
                    reason_code = (
                        f"volatility_targeting:{cfg.rebalance_frequency}:deferred_retry"
                    )
                elif rebalance_handled_today:
                    reason_code = "hold_after_rebalance"

            # Record position states with currently effective active_targets (R02)
            for inst in instruments:
                pos = positions.get(inst)
                val_price = session.assets[inst].valuation_price
                pos_states[inst] = PositionState(
                    instrument=inst,
                    quantity=pos.quantity if pos is not None else 0.0,
                    market_price=val_price,
                    target_weight=active_targets[inst],
                    actual_weight=actual_weights[inst],
                    entry_price=pos.entry_price if pos is not None else None,
                    entry_date=pos.entry_date if pos is not None else None,
                    holding_sessions=pos.holding_sessions if pos is not None else 0,
                )

            pending_inflow_cash = sum(
                amt for queue in pending_inflows.values() for _, amt in queue
            )
            rebalance_decision_formed = bool(
                is_rebalance_day
                and pending_targets is not None
                and pending_decision_date == day
            )
            emitted_decision_weights = (
                dict(pending_targets)
                if rebalance_decision_formed and pending_targets is not None
                else dict(active_targets)
            )
            active_nominal_exposure = (
                active_targets[cfg.base_instrument]
                + cfg.leverage_multiple * active_targets[cfg.leveraged_instrument]
            )
            pending_nominal_exposure = (
                (
                    pending_targets[cfg.base_instrument]
                    + cfg.leverage_multiple * pending_targets[cfg.leveraged_instrument]
                )
                if pending_targets is not None
                else None
            )
            decisions.append(
                PortfolioDecision(
                    decision_id=f"{self.strategy_id}:dec:{day.isoformat()}",
                    portfolio_id=market_data.portfolio_id,
                    strategy_id=self.strategy_id,
                    decision_date=day,
                    target_weights=emitted_decision_weights,
                    reasons={inst: reason_code for inst in instruments},
                )
            )
            turnover = (
                session_turnover_notional / total_equity if total_equity > 0 else 0.0
            )
            snapshots.append(
                PortfolioSnapshot(
                    snapshot_id=f"{self.strategy_id}:{market_data.portfolio_id}:{day.isoformat()}",
                    portfolio_id=market_data.portfolio_id,
                    strategy_id=self.strategy_id,
                    session_date=day,
                    cash=cash,
                    collateral_reserved=0.0,
                    positions=pos_states,
                    gross_exposure=gross_exp,
                    net_exposure=net_exp,
                    total_equity=total_equity,
                    turnover=turnover,
                    transaction_cost=session_cost,
                    currency=market_data.currency,
                    max_gross_exposure=max(cfg.max_gross_exposure, gross_exp),
                    diagnostics={
                        "rebalance_frequency": cfg.rebalance_frequency,
                        "rebalance_timing": resolved_timing,
                        "is_rebalance_decision_day": rebalance_decision_formed,
                        "estimated_volatility": vol_obs.estimated_volatility,
                        "candidate_target_nominal_exposure": vol_obs.target_nominal_exposure,
                        "candidate_target_weights": dict(decision_targets),
                        "pending_target_nominal_exposure": pending_nominal_exposure,
                        "pending_target_weights": (
                            dict(pending_targets)
                            if pending_targets is not None
                            else None
                        ),
                        "pending_decision_date": (
                            pending_decision_date.isoformat()
                            if pending_decision_date is not None
                            else None
                        ),
                        "active_target_nominal_exposure": active_nominal_exposure,
                        "active_target_weights": dict(active_targets),
                        "target_nominal_exposure": vol_obs.target_nominal_exposure,
                        "allocatable_target_nominal_exposure": alloc_target_nominal,
                        "actual_nominal_exposure": actual_nominal_exposure,
                        "clipped": vol_obs.clipped,
                        "fallback_reason": vol_obs.fallback_reason,
                        "replaced_pending_decision_date": (
                            replaced_pending_date.isoformat()
                            if replaced_pending_date is not None
                            else None
                        ),
                        "retained_dividend_cash": retained_dividend_cash,
                        "retained_dividend_cash_ratio": retained_div_ratio,
                        "pending_inflow_cash": pending_inflow_cash,
                        "tradable_cash": tradable_cash,
                        "allocatable_equity": allocatable_equity,
                        "observed_union_missing_session_limitation": (
                            "observed_union cannot detect sessions where all instruments are simultaneously missing"
                            if market_data.calendar_id == "observed-union"
                            else None
                        ),
                        "valuation": {
                            inst: {
                                "stale": st.valuation_stale,
                                "date": st.valuation_date.isoformat()
                                if st.valuation_date
                                else None,
                                "status": st.status,
                            }
                            for inst, st in session.assets.items()
                        },
                    },
                    external_cash_flow=session_cf,
                    cumulative_invested_capital=cumulative_invested,
                    dividend_income=session_div,
                )
            )

        return PortfolioResultBatch(
            portfolio_id=market_data.portfolio_id,
            strategy_id=self.strategy_id,
            initial_capital=self.initial_capital,
            currency=market_data.currency,
            periods_per_year=market_data.periods_per_year,
            decisions=tuple(decisions),
            trades=tuple(trades),
            snapshots=tuple(snapshots),
            assumptions={
                "strategy_kind": "volatility_targeting",
                "signal_instrument": cfg.signal_instrument,
                "base_instrument": cfg.base_instrument,
                "leveraged_instrument": cfg.leveraged_instrument,
                "target_volatility": cfg.target_volatility,
                "lookback_window": cfg.lookback_window,
                "leverage_multiple": cfg.leverage_multiple,
                "annualization_factor": cfg.annualization_factor,
                "signal_split_mode": cfg.signal_split_mode,
                "initial_fallback_exposure": cfg.initial_fallback_exposure,
                "rebalance_frequency": cfg.rebalance_frequency,
                "rebalance_timing": resolved_timing,
                "calendar_mode": (
                    "observed_union_exploratory"
                    if market_data.calendar_id == "observed-union"
                    else "explicit_calendar"
                ),
                "execution_timing": "close_confirmed_next_tradable_session",
                "execution_price_semantics": exec_cfg.execution_price_semantics,
                "max_gross_exposure": cfg.max_gross_exposure,
                "rebalance_tolerance": cfg.rebalance_tolerance,
                "fee_bps": exec_cfg.fee_bps,
                "buy_fee_bps": exec_cfg.buy_fee_bps,
                "sell_fee_bps": exec_cfg.sell_fee_bps,
                "min_fee": exec_cfg.min_fee,
                "sell_tax_bps": exec_cfg.sell_tax_bps,
                "slippage_bps": exec_cfg.slippage_bps,
                "dividend_mode": exec_cfg.dividend_mode,
                "apply_splits": exec_cfg.apply_splits,
                "tradability_verified": False,
            },
        )
