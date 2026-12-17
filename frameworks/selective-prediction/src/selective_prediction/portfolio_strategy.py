"""Multi-asset Allocation Policy, execution simulation, and portfolio accounting."""

from __future__ import annotations

import calendar as std_calendar
import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date

from .composition import SignalCompatibility, validate_signal_compatibility
from .contracts import (
    ContractValidationError,
    PredictionBatch,
    SelectionStatus,
)
from .portfolio_contracts import (
    AlignedAssetState,
    CommonEvaluationWindow,
    PortfolioDecision,
    PortfolioMarketData,
    PortfolioResultBatch,
    PortfolioSnapshot,
    PortfolioTrade,
    PositionState,
    align_portfolio_sessions,
)
from .regime import MarketRegimeDetector, RegimeDetectorConfig


def _finite(value: float, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractValidationError(f"{field} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ContractValidationError(f"{field} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class InstrumentCostConfig:
    """Differentiated per-instrument transaction cost parameters."""

    buy_fee_bps: float = 0.0
    sell_fee_bps: float = 0.0
    min_fee: float = 0.0
    sell_tax_bps: float = 0.0
    slippage_bps: float = 0.0

    def __post_init__(self) -> None:
        buy_fee = _finite(self.buy_fee_bps, "buy_fee_bps")
        sell_fee = _finite(self.sell_fee_bps, "sell_fee_bps")
        min_fee = _finite(self.min_fee, "min_fee")
        sell_tax = _finite(self.sell_tax_bps, "sell_tax_bps")
        slip = _finite(self.slippage_bps, "slippage_bps")
        if buy_fee < 0 or sell_fee < 0 or min_fee < 0 or sell_tax < 0 or slip < 0:
            raise ContractValidationError("all cost parameters must be nonnegative")
        if (buy_fee + slip) >= 10000 or (sell_fee + sell_tax + slip) >= 10000:
            raise ContractValidationError("total bps cost rate must be < 10000")
        object.__setattr__(self, "buy_fee_bps", buy_fee)
        object.__setattr__(self, "sell_fee_bps", sell_fee)
        object.__setattr__(self, "min_fee", min_fee)
        object.__setattr__(self, "sell_tax_bps", sell_tax)
        object.__setattr__(self, "slippage_bps", slip)

    def compute_trade_costs(
        self, notional: float, side: str
    ) -> tuple[float, float, float]:
        """Return (fee_amount, tax_amount, slippage_amount) for a trade notional."""
        if notional <= 0.0:
            return 0.0, 0.0, 0.0
        slip = notional * (self.slippage_bps / 10000.0)
        if side in ("buy", "cover"):
            prop_fee = notional * (self.buy_fee_bps / 10000.0)
            fee = max(prop_fee, self.min_fee)
            return fee, 0.0, slip
        if side in ("sell", "short"):
            prop_fee = notional * (self.sell_fee_bps / 10000.0)
            fee = max(prop_fee, self.min_fee)
            tax = notional * (self.sell_tax_bps / 10000.0)
            return fee, tax, slip
        raise ContractValidationError(f"unsupported trade side {side!r}")

    def max_affordable_buy_notional(self, available_cash: float) -> float:
        """Compute maximum buy notional such that notional + fee + slippage <= available_cash."""
        if available_cash <= 0.0:
            return 0.0
        buy_rate = self.buy_fee_bps / 10000.0
        slip_rate = self.slippage_bps / 10000.0
        n_prop = available_cash / (1.0 + buy_rate + slip_rate)
        if n_prop * buy_rate >= self.min_fee:
            return n_prop
        if available_cash <= self.min_fee:
            return 0.0
        return max(0.0, (available_cash - self.min_fee) / (1.0 + slip_rate))


@dataclass(frozen=True, slots=True)
class CashFlowScheduleConfig:
    """Periodic external cash contribution schedule and non-trading-day rule."""

    contribution_amount: float = 0.0
    frequency: str = "monthly"
    day_of_month: int = 1
    non_trading_day_rule: str = "next_trading_day"
    custom_dates: tuple[date, ...] = ()
    invest_on_contribution: bool = True

    def __post_init__(self) -> None:
        amt = _finite(self.contribution_amount, "contribution_amount")
        if amt < 0.0:
            raise ContractValidationError("contribution_amount must be nonnegative")
        if self.frequency not in ("monthly", "custom_dates"):
            raise ContractValidationError(
                "frequency must be 'monthly' or 'custom_dates'"
            )
        if (
            isinstance(self.day_of_month, bool)
            or not isinstance(self.day_of_month, int)
            or not (1 <= self.day_of_month <= 31)
        ):
            raise ContractValidationError("day_of_month must be between 1 and 31")
        if self.non_trading_day_rule not in (
            "next_trading_day",
            "previous_trading_day",
            "skip",
        ):
            raise ContractValidationError(
                "non_trading_day_rule must be 'next_trading_day', 'previous_trading_day', or 'skip'"
            )
        object.__setattr__(self, "contribution_amount", amt)


def _resolve_contribution_dates(
    sessions: tuple[date, ...], schedule: CashFlowScheduleConfig | None
) -> set[date]:
    """Resolve scheduled contribution dates onto trading sessions without lookahead."""
    if schedule is None or schedule.contribution_amount <= 0.0 or not sessions:
        return set()
    session_set = set(sessions)
    selected: set[date] = set()

    if schedule.frequency == "custom_dates":
        target_dates = sorted(set(schedule.custom_dates))
    else:
        # Generate monthly target calendar dates within [sessions[0], sessions[-1]]
        start_ym = (sessions[0].year, sessions[0].month)
        end_ym = (sessions[-1].year, sessions[-1].month)
        target_dates = []
        y, m = start_ym
        while (y, m) <= end_ym:
            last_dom = std_calendar.monthrange(y, m)[1]
            target_dates.append(date(y, m, min(schedule.day_of_month, last_dom)))
            if m == 12:
                y, m = y + 1, 1
            else:
                m += 1

    for target in target_dates:
        if target in session_set:
            selected.add(target)
        elif schedule.non_trading_day_rule == "next_trading_day":
            for s in sessions:
                if s >= target:
                    selected.add(s)
                    break
        elif schedule.non_trading_day_rule == "previous_trading_day":
            for s in reversed(sessions):
                if s <= target:
                    selected.add(s)
                    break
        # "skip": do nothing if target is not a trading session
    return selected


@dataclass(frozen=True, slots=True)
class RegimeAllocationConfig:
    """Mapping from market regime states to target portfolio weights."""

    detector_config: RegimeDetectorConfig
    regime_weights: Mapping[str, Mapping[str, float]]
    max_gross_exposure: float = 1.0
    rebalance_tolerance: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.detector_config, RegimeDetectorConfig):
            raise ContractValidationError(
                "detector_config must be a RegimeDetectorConfig"
            )
        mg = _finite(self.max_gross_exposure, "max_gross_exposure")
        tol = _finite(self.rebalance_tolerance, "rebalance_tolerance")
        if mg <= 0.0:
            raise ContractValidationError("max_gross_exposure must be positive")
        if tol < 0.0:
            raise ContractValidationError("rebalance_tolerance must be nonnegative")
        if not isinstance(self.regime_weights, Mapping) or not self.regime_weights:
            raise ContractValidationError("regime_weights must be a non-empty mapping")
        for regime_id, weights in self.regime_weights.items():
            if not isinstance(regime_id, str) or not regime_id.strip():
                raise ContractValidationError(
                    "regime_weights keys must be non-empty strings"
                )
            if not isinstance(weights, Mapping):
                raise ContractValidationError(
                    f"regime_weights[{regime_id!r}] must be a mapping"
                )
            total_w = 0.0
            for inst, w in weights.items():
                if not isinstance(inst, str) or not inst.strip():
                    raise ContractValidationError(
                        "instrument key must be a non-empty string"
                    )
                w_val = _finite(w, f"regime_weights[{regime_id!r}][{inst!r}]")
                if w_val < 0.0:
                    raise ContractValidationError(
                        f"regime_weights[{regime_id!r}][{inst!r}] must be nonnegative"
                    )
                total_w += w_val
            if total_w > mg + 1e-9:
                raise ContractValidationError(
                    f"regime_weights[{regime_id!r}] sum {total_w} exceeds max_gross_exposure {mg}"
                )
        object.__setattr__(self, "max_gross_exposure", mg)
        object.__setattr__(self, "rebalance_tolerance", tol)


@dataclass(frozen=True, slots=True)
class AllocationPolicyConfig:
    """Configurable Allocation Policy parameters separated from execution/accounting."""

    target_weight_per_signal: float = 0.25
    max_gross_exposure: float = 1.0
    max_single_weight: float = 1.0
    allow_short: bool = False
    per_instrument_thresholds: Mapping[str, float] | None = None
    competition_rule: str = "proportional"
    instrument_priority: tuple[str, ...] = ()
    flip_on_reversal: bool = False

    def __post_init__(self) -> None:
        tw = _finite(self.target_weight_per_signal, "target_weight_per_signal")
        mg = _finite(self.max_gross_exposure, "max_gross_exposure")
        ms = _finite(self.max_single_weight, "max_single_weight")
        if tw <= 0 or mg <= 0 or ms <= 0:
            raise ContractValidationError(
                "target_weight_per_signal, max_gross_exposure, and max_single_weight must be positive"
            )
        if ms > mg + 1e-12:
            raise ContractValidationError(
                "max_single_weight cannot exceed max_gross_exposure"
            )
        if self.competition_rule not in ("proportional", "instrument_priority"):
            raise ContractValidationError(
                "competition_rule must be 'proportional' or 'instrument_priority'"
            )
        if self.per_instrument_thresholds is not None:
            for inst, thr in self.per_instrument_thresholds.items():
                _finite(thr, f"per_instrument_thresholds[{inst}]")


@dataclass(frozen=True, slots=True)
class ExecutionConfig:
    """Daily minimum-fidelity execution simulation and risk exit configuration."""

    take_profit_pct: float | None = None
    max_holding_periods: int | None = None
    holding_unit: str = "trading_sessions"
    fee_bps: float = 0.0
    slippage_bps: float = 0.0
    execution_price_semantics: str = "next_session_close_proxy"
    intraday_ohlc_take_profit: bool = False
    buy_fee_bps: float | None = None
    sell_fee_bps: float | None = None
    min_fee: float = 0.0
    sell_tax_bps: float = 0.0
    per_instrument_costs: Mapping[str, InstrumentCostConfig] | None = None
    dividend_mode: str = "none"
    apply_splits: bool = False

    def __post_init__(self) -> None:
        if self.take_profit_pct is not None:
            tp = _finite(self.take_profit_pct, "take_profit_pct")
            if tp <= 0:
                raise ContractValidationError("take_profit_pct must be positive")
        if self.max_holding_periods is not None and (
            isinstance(self.max_holding_periods, bool) or self.max_holding_periods < 1
        ):
            raise ContractValidationError(
                "max_holding_periods must be a positive integer"
            )
        if self.holding_unit not in ("trading_sessions", "calendar_days"):
            raise ContractValidationError(
                "holding_unit must be 'trading_sessions' or 'calendar_days'"
            )
        fee = _finite(self.fee_bps, "fee_bps")
        slip = _finite(self.slippage_bps, "slippage_bps")
        min_fee = _finite(self.min_fee, "min_fee")
        sell_tax = _finite(self.sell_tax_bps, "sell_tax_bps")
        buy_fee = (
            fee
            if self.buy_fee_bps is None
            else _finite(self.buy_fee_bps, "buy_fee_bps")
        )
        sell_fee = (
            fee
            if self.sell_fee_bps is None
            else _finite(self.sell_fee_bps, "sell_fee_bps")
        )
        if (
            fee < 0
            or slip < 0
            or min_fee < 0
            or sell_tax < 0
            or buy_fee < 0
            or sell_fee < 0
        ):
            raise ContractValidationError(
                "fee, tax, min_fee, and slippage must be nonnegative"
            )
        if (buy_fee + slip) >= 10000 or (sell_fee + sell_tax + slip) >= 10000:
            raise ContractValidationError(
                "fee_bps, sell_tax_bps, and slippage_bps must sum to < 10000"
            )
        if self.dividend_mode not in ("none", "cash", "reinvest"):
            raise ContractValidationError(
                "dividend_mode must be 'none', 'cash', or 'reinvest'"
            )
        if self.intraday_ohlc_take_profit:
            raise ContractValidationError(
                "intraday OHLC take-profit requires separate gap/bar-ambiguity contract approval"
            )

    def cost_for(self, instrument: str) -> InstrumentCostConfig:
        """Return effective InstrumentCostConfig for the given instrument."""
        if self.per_instrument_costs and instrument in self.per_instrument_costs:
            return self.per_instrument_costs[instrument]
        return InstrumentCostConfig(
            buy_fee_bps=self.fee_bps if self.buy_fee_bps is None else self.buy_fee_bps,
            sell_fee_bps=self.fee_bps
            if self.sell_fee_bps is None
            else self.sell_fee_bps,
            min_fee=self.min_fee,
            sell_tax_bps=self.sell_tax_bps,
            slippage_bps=self.slippage_bps,
        )


@dataclass
class _OpenPosition:
    instrument: str
    quantity: float
    entry_price: float
    entry_date: date
    collateral: float = 0.0
    holding_sessions: int = 0


@dataclass(frozen=True)
class _PendingOrder:
    instrument: str
    decision_date: date
    action: str  # "exit" | "enter"
    target_weight: float
    reason: str


def _extract_signal_direction(
    state: AlignedAssetState,
    *,
    allow_short: bool,
    thresholds: Mapping[str, float] | None,
) -> int | None:
    """Return +1, -1, or None. Non-accepted/missing signals NEVER default to sell/short."""
    if (
        state.prediction is None
        or state.selection is None
        or state.selection.status is not SelectionStatus.ACCEPTED
    ):
        return None
    pred = state.prediction
    if thresholds and state.instrument in thresholds:
        if pred.reliability is None or pred.reliability.value is None:
            return None
        if pred.reliability.value < thresholds[state.instrument]:
            return None

    if pred.prediction_type == "binary_direction":
        if pred.prediction_value == 1:
            return 1
        return None
    if pred.prediction_type == "direction":
        if pred.prediction_value == 1:
            return 1
        if pred.prediction_value == -1:
            return -1 if allow_short else None
    return None


def _resolve_competition(
    desired: Mapping[str, float],
    remaining_budget: float,
    policy: AllocationPolicyConfig,
) -> dict[str, float]:
    """Deterministically allocate remaining gross exposure budget among entry candidates."""
    if not desired or remaining_budget <= 1e-12:
        return {}
    total_abs = sum(abs(w) for w in desired.values())
    if total_abs <= remaining_budget + 1e-12:
        return dict(desired)
    if policy.competition_rule == "proportional":
        scale = remaining_budget / total_abs
        return {inst: w * scale for inst, w in desired.items()}
    # Deterministic instrument_priority order
    priority_rank = {inst: idx for idx, inst in enumerate(policy.instrument_priority)}
    ordered = sorted(
        desired, key=lambda inst: (priority_rank.get(inst, len(priority_rank)), inst)
    )
    allocated: dict[str, float] = {}
    budget = remaining_budget
    for inst in ordered:
        if budget <= 1e-12:
            break
        raw = desired[inst]
        mag = min(abs(raw), budget)
        if mag > 1e-12:
            allocated[inst] = math.copysign(mag, raw)
            budget -= mag
    return allocated


def _validate_action_availability(
    assets: Mapping[str, AlignedAssetState], config: ExecutionConfig
) -> None:
    for state in assets.values():
        for event in state.corporate_actions:
            if (event.kind == "split" and config.apply_splits) or (
                event.kind == "cash_dividend" and config.dividend_mode != "none"
            ):
                event.require_daily_availability()


def _validate_accounting_semantics(
    market_data: PortfolioMarketData, config: ExecutionConfig, window_end: date
) -> None:
    for inst, md in market_data.assets.items():
        events = [
            event for group in md.actions_by_session().values() for event in group
        ]
        for event in events:
            if event.effective_session > window_end:
                continue
            if event.kind == "split" and config.apply_splits:
                if md.adjustment_semantics in ("split_adjusted", "total_return_proxy"):
                    raise ContractValidationError(
                        f"cannot apply split accounting to adjusted series {inst!r}"
                    )
                if md.adjustment_semantics != "unadjusted_close":
                    raise ContractValidationError(
                        f"unknown price semantics for corporate actions on {inst!r}"
                    )
            elif event.kind == "cash_dividend" and config.dividend_mode != "none":
                if md.adjustment_semantics == "total_return_proxy":
                    raise ContractValidationError(
                        f"cannot credit dividends on total_return_proxy series {inst!r}"
                    )
                if md.adjustment_semantics not in (
                    "unadjusted_close",
                    "split_adjusted",
                ):
                    raise ContractValidationError(
                        f"unknown price semantics for corporate actions on {inst!r}"
                    )


class MultiAssetBuyAndHoldStrategy:
    """Multi-asset Buy and Hold: equal-weight default, configurable weights, no rebalancing."""

    def __init__(
        self,
        *,
        strategy_id: str = "buy_and_hold_multi_asset",
        initial_capital: float = 100000.0,
        weights: Mapping[str, float] | None = None,
        max_gross_exposure: float = 1.0,
        fee_bps: float = 0.0,
        slippage_bps: float = 0.0,
        cash_flow_schedule: CashFlowScheduleConfig | None = None,
        execution_config: ExecutionConfig | None = None,
    ):
        if not strategy_id.strip():
            raise ContractValidationError("strategy_id must be nonempty")
        self.strategy_id = strategy_id
        self.initial_capital = _finite(initial_capital, "initial_capital")
        if self.initial_capital <= 0:
            raise ContractValidationError("initial_capital must be positive")
        self.max_gross_exposure = _finite(max_gross_exposure, "max_gross_exposure")
        if self.max_gross_exposure <= 0:
            raise ContractValidationError("max_gross_exposure must be positive")
        self.fee_bps = _finite(fee_bps, "fee_bps")
        self.slippage_bps = _finite(slippage_bps, "slippage_bps")
        if (
            self.fee_bps < 0
            or self.slippage_bps < 0
            or (self.fee_bps + self.slippage_bps) >= 10000
        ):
            raise ContractValidationError("invalid fee_bps or slippage_bps")
        self.cash_flow_schedule = cash_flow_schedule
        self.execution_config = execution_config
        self.weights: dict[str, float] | None = None
        if weights is not None:
            cleaned = {}
            for inst, w in weights.items():
                val = _finite(w, f"weights[{inst}]")
                if val < 0:
                    raise ContractValidationError(
                        "Buy and Hold initial weights must be nonnegative"
                    )
                cleaned[inst] = val
            if sum(cleaned.values()) > self.max_gross_exposure + 1e-9:
                raise ContractValidationError(
                    "sum of initial weights exceeds max_gross_exposure"
                )
            self.weights = cleaned

    def run(
        self,
        market_data: PortfolioMarketData,
        window: CommonEvaluationWindow,
        predictions: Mapping[str, PredictionBatch] | None = None,
    ) -> PortfolioResultBatch:
        del predictions  # Buy and Hold does not require predictions.
        instruments = sorted(market_data.assets)
        if self.weights is not None:
            unknown = set(self.weights) - set(instruments)
            if unknown:
                raise ContractValidationError(
                    f"weights reference unknown instruments: {sorted(unknown)}"
                )
            target_weights = {inst: self.weights.get(inst, 0.0) for inst in instruments}
        else:
            equal = self.max_gross_exposure / len(instruments)
            target_weights = {inst: equal for inst in instruments}

        exec_cfg = self.execution_config or ExecutionConfig(
            fee_bps=self.fee_bps,
            slippage_bps=self.slippage_bps,
        )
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

        cash = self.initial_capital
        cumulative_invested = self.initial_capital
        positions: dict[str, _OpenPosition] = {}
        entered: set[str] = set()
        pending_contributions: dict[str, list[tuple[date, float]]] = {
            inst: [] for inst in instruments
        }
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

            if day in contribution_dates and contribution_amount > 0.0:
                session_cf = contribution_amount
                cash += session_cf
                cumulative_invested += session_cf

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

            # Precommitted initial entry on each instrument's first tradable session.
            for inst in instruments:
                if inst in entered:
                    continue
                weight = target_weights[inst]
                if weight <= 0:
                    entered.add(inst)
                    continue
                state = session.assets[inst]
                if not state.tradable or state.execution_price is None:
                    continue
                cost_cfg = exec_cfg.cost_for(inst)
                gross_budget = self.initial_capital * weight
                notional = min(gross_budget, cost_cfg.max_affordable_buy_notional(cash))
                if notional <= 1e-9:
                    entered.add(inst)
                    continue
                fee, tax, slip = cost_cfg.compute_trade_costs(notional, "buy")
                qty = notional / state.execution_price
                cash -= notional + fee + tax + slip
                if abs(cash) < 1e-9:
                    cash = 0.0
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
                        reason="initial_buy_and_hold",
                    )
                )
                session_turnover_notional += notional
                session_cost += fee + tax + slip

            # Invest scheduled cash inflows / reinvested dividends on the next tradable session.
            if cash > 1e-9:
                for inst in instruments:
                    state = session.assets[inst]
                    if not state.tradable or state.execution_price is None:
                        continue
                    if not pending_contributions[inst]:
                        continue
                    pending_decision_date, pending_budget = pending_contributions[inst][
                        0
                    ]
                    cost_cfg = exec_cfg.cost_for(inst)
                    budget = min(pending_budget, cash)
                    notional = cost_cfg.max_affordable_buy_notional(budget)
                    if notional <= 1e-9:
                        continue
                    fee, tax, slip = cost_cfg.compute_trade_costs(notional, "buy")
                    qty = notional / state.execution_price
                    cash -= notional + fee + tax + slip
                    if abs(cash) < 1e-9:
                        cash = 0.0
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
                            decision_date=pending_decision_date,
                            execution_date=day,
                            side="buy",
                            quantity_delta=qty,
                            execution_price=state.execution_price,
                            notional=notional,
                            fee_amount=fee,
                            slippage_amount=slip,
                            tax_amount=tax,
                            reason="cash_flow_buy_and_hold",
                        )
                    )
                    session_turnover_notional += notional
                    session_cost += fee + tax + slip
                    remaining = pending_budget - (notional + fee + tax + slip)
                    if remaining <= 1e-7:
                        pending_contributions[inst].pop(0)
                    else:
                        pending_contributions[inst][0] = (
                            pending_decision_date,
                            remaining,
                        )

            if session_idx > 0:
                for inst, pos in positions.items():
                    if session.assets[inst].tradable and pos.entry_date < day:
                        pos.holding_sessions += 1

            # Mark to market
            long_val = 0.0
            pos_values: dict[str, float] = {}
            for inst in instruments:
                pos = positions.get(inst)
                val_price = session.assets[inst].valuation_price
                if pos is not None and val_price is not None:
                    mv = pos.quantity * val_price
                    pos_values[inst] = mv
                    long_val += mv
                else:
                    pos_values[inst] = 0.0
            total_equity = cash + long_val

            pos_states: dict[str, PositionState] = {}
            gross_exp = 0.0
            net_exp = 0.0
            for inst in instruments:
                pos = positions.get(inst)
                val_price = session.assets[inst].valuation_price
                w_actual = pos_values[inst] / total_equity if total_equity > 0 else 0.0
                gross_exp += abs(w_actual)
                net_exp += w_actual
                pos_states[inst] = PositionState(
                    instrument=inst,
                    quantity=pos.quantity if pos is not None else 0.0,
                    market_price=val_price,
                    target_weight=target_weights[inst],
                    actual_weight=w_actual,
                    entry_price=pos.entry_price if pos is not None else None,
                    entry_date=pos.entry_date if pos is not None else None,
                    holding_sessions=pos.holding_sessions if pos is not None else 0,
                )

            if (
                session_cf > 0.0
                and (
                    self.cash_flow_schedule is None
                    or self.cash_flow_schedule.invest_on_contribution
                )
            ) or (session_div > 0.0 and exec_cfg.dividend_mode == "reinvest"):
                deploy_amount = (
                    session_cf
                    if self.cash_flow_schedule is None
                    or self.cash_flow_schedule.invest_on_contribution
                    else 0.0
                ) + (session_div if exec_cfg.dividend_mode == "reinvest" else 0.0)
                for inst, weight in target_weights.items():
                    if weight > 0:
                        pending_contributions[inst].append(
                            (day, deploy_amount * weight)
                        )

            decisions.append(
                PortfolioDecision(
                    decision_id=f"{self.strategy_id}:dec:{day.isoformat()}",
                    portfolio_id=market_data.portfolio_id,
                    strategy_id=self.strategy_id,
                    decision_date=day,
                    target_weights=target_weights
                    if session_idx == 0
                    else {inst: pos_states[inst].actual_weight for inst in instruments},
                    reasons={
                        inst: (
                            "initial_allocation"
                            if session_idx == 0
                            else "hold_no_rebalance"
                        )
                        for inst in instruments
                    },
                )
            )
            turnover = (
                session_turnover_notional / total_equity if total_equity > 0 else 0.0
            )
            if self.cash_flow_schedule is None and self.execution_config is None:
                turnover = session_turnover_notional / self.initial_capital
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
                    max_gross_exposure=max(self.max_gross_exposure, gross_exp),
                    diagnostics={
                        "rebalancing": "none",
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
                "rebalancing": "none",
                "initial_weights": target_weights,
                "fee_bps": exec_cfg.fee_bps,
                "slippage_bps": exec_cfg.slippage_bps,
                "execution_assumption": "precommitted_initial_session_fill",
                "tradability_verified": False,
                "short_borrow_and_dividend_compensation": (
                    "not_applicable_long_only"
                    if exec_cfg.dividend_mode == "none"
                    else f"dividend_mode:{exec_cfg.dividend_mode}"
                ),
            },
        )


class MultiAssetPortfolioStrategy:
    """Signal-driven multi-asset portfolio strategy separating allocation, execution, and accounting."""

    def __init__(
        self,
        *,
        strategy_id: str = "multi_asset_portfolio_strategy",
        initial_capital: float = 100000.0,
        allocation_policy: AllocationPolicyConfig | None = None,
        execution_config: ExecutionConfig | None = None,
        compatibility: SignalCompatibility | None = None,
    ):
        if not strategy_id.strip():
            raise ContractValidationError("strategy_id must be nonempty")
        self.strategy_id = strategy_id
        self.initial_capital = _finite(initial_capital, "initial_capital")
        if self.initial_capital <= 0:
            raise ContractValidationError("initial_capital must be positive")
        self.allocation_policy = allocation_policy or AllocationPolicyConfig()
        self.execution_config = execution_config or ExecutionConfig()
        self.compatibility = compatibility or SignalCompatibility(
            prediction_types=("binary_direction", "direction"),
            allowed_frequencies=("daily",),
        )

    def run(
        self,
        market_data: PortfolioMarketData,
        window: CommonEvaluationWindow,
        predictions: Mapping[str, PredictionBatch] | None = None,
    ) -> PortfolioResultBatch:
        if any(
            window.start <= event.effective_session <= window.end
            for md in market_data.assets.values()
            for event in md.corporate_actions
        ):
            raise ContractValidationError(
                "independent actions require a supported daily accounting strategy"
            )
        validated_preds: dict[str, PredictionBatch] | None = None
        method_ids: set[str] = set()
        variant_ids: set[str] = set()
        if predictions is not None:
            validated_preds = {}
            for inst, batch in predictions.items():
                if inst not in market_data.assets:
                    raise ContractValidationError(
                        f"predictions contain unknown instrument {inst!r}"
                    )
                checked = validate_signal_compatibility(
                    batch, self.compatibility, market_data=market_data.assets[inst]
                )
                validated_preds[inst] = checked
                for pred in checked.predictions:
                    method_ids.add(pred.method_id)
                    variant_ids.add(pred.variant_id)

        aligned = align_portfolio_sessions(
            market_data, window, predictions=validated_preds
        )
        instruments = sorted(market_data.assets)
        policy = self.allocation_policy
        exec_cfg = self.execution_config
        fee_rate = exec_cfg.fee_bps / 10000.0
        slip_rate = exec_cfg.slippage_bps / 10000.0
        cost_rate = fee_rate + slip_rate

        cash = self.initial_capital
        collateral_reserved = 0.0
        positions: dict[str, _OpenPosition] = {}
        active_target_weights: dict[str, float] = {inst: 0.0 for inst in instruments}
        pending: dict[str, _PendingOrder] = {}
        decisions: list[PortfolioDecision] = []
        trades: list[PortfolioTrade] = []
        snapshots: list[PortfolioSnapshot] = []
        trade_seq = 0

        def _current_equity(
            session_assets: Mapping[str, AlignedAssetState], *, use_exec: bool = False
        ) -> float:
            total = cash + collateral_reserved
            for inst, pos in positions.items():
                st = session_assets[inst]
                price = (
                    st.execution_price
                    if use_exec and st.execution_price is not None
                    else st.valuation_price
                )
                if price is None:
                    price = pos.entry_price
                if pos.quantity > 0:
                    total += pos.quantity * price
                else:
                    total += abs(pos.quantity) * (pos.entry_price - price)
            return total

        for session in aligned:
            day = session.session_date
            session_turnover_notional = 0.0
            session_cost = 0.0

            # Step 1: Execute pending EXITS first on tradable sessions.
            for inst in sorted(pending):
                order = pending[inst]
                if order.action != "exit":
                    continue
                st = session.assets[inst]
                if not st.tradable or st.execution_price is None:
                    continue  # Defer to next tradable session.
                pos = positions.pop(inst, None)
                pending.pop(inst)
                if pos is None:
                    continue
                fill_price = st.execution_price
                abs_qty = abs(pos.quantity)
                notional = abs_qty * fill_price
                fee = notional * fee_rate
                slip = notional * slip_rate
                if pos.quantity > 0:
                    cash += notional - (fee + slip)
                    side = "sell"
                    qty_delta = -abs_qty
                else:
                    realized_pnl = abs_qty * (pos.entry_price - fill_price)
                    collateral_reserved -= pos.collateral
                    if abs(collateral_reserved) < 1e-9:
                        collateral_reserved = 0.0
                    cash += pos.collateral + realized_pnl - (fee + slip)
                    side = "cover"
                    qty_delta = abs_qty
                trade_seq += 1
                trades.append(
                    PortfolioTrade(
                        trade_id=f"{self.strategy_id}:{trade_seq}:{inst}:{day.isoformat()}",
                        portfolio_id=market_data.portfolio_id,
                        strategy_id=self.strategy_id,
                        instrument=inst,
                        decision_date=order.decision_date,
                        execution_date=day,
                        side=side,
                        quantity_delta=qty_delta,
                        execution_price=fill_price,
                        notional=notional,
                        fee_amount=fee,
                        slippage_amount=slip,
                        reason=order.reason,
                    )
                )
                session_turnover_notional += notional
                session_cost += fee + slip

            # Step 2: Execute pending ENTRIES on tradable sessions within cash & gross caps.
            equity_before_entries = _current_equity(session.assets, use_exec=True)
            current_gross_notional = 0.0
            for inst, pos in positions.items():
                st = session.assets[inst]
                price = (
                    st.execution_price
                    if st.execution_price is not None
                    else (st.valuation_price or pos.entry_price)
                )
                current_gross_notional += abs(pos.quantity) * price

            entry_orders = [
                pending[inst]
                for inst in sorted(pending)
                if pending[inst].action == "enter"
            ]
            for order in entry_orders:
                inst = order.instrument
                st = session.assets[inst]
                if not st.tradable or st.execution_price is None:
                    continue  # Defer to next tradable session.
                pending.pop(inst)
                if inst in positions:
                    continue
                fill_price = st.execution_price
                max_gross_dollars = max(
                    0.0,
                    policy.max_gross_exposure * equity_before_entries
                    - current_gross_notional,
                )
                max_single_dollars = policy.max_single_weight * equity_before_entries
                desired_notional = min(
                    abs(order.target_weight) * equity_before_entries,
                    max_single_dollars,
                    max_gross_dollars,
                )
                # Ensure cash covers notional (or 100% short collateral) + fees/slippage.
                max_cash_notional = max(0.0, cash / (1.0 + cost_rate))
                notional = min(desired_notional, max_cash_notional)
                if notional <= 1e-9:
                    continue
                fee = notional * fee_rate
                slip = notional * slip_rate
                abs_qty = notional / fill_price
                if order.target_weight > 0:
                    cash -= notional + fee + slip
                    if abs(cash) < 1e-9:
                        cash = 0.0
                    positions[inst] = _OpenPosition(
                        instrument=inst,
                        quantity=abs_qty,
                        entry_price=fill_price,
                        entry_date=day,
                        collateral=0.0,
                        holding_sessions=0,
                    )
                    side = "buy"
                    qty_delta = abs_qty
                else:
                    cash -= notional + fee + slip
                    if abs(cash) < 1e-9:
                        cash = 0.0
                    collateral_reserved += notional
                    positions[inst] = _OpenPosition(
                        instrument=inst,
                        quantity=-abs_qty,
                        entry_price=fill_price,
                        entry_date=day,
                        collateral=notional,
                        holding_sessions=0,
                    )
                    side = "short"
                    qty_delta = -abs_qty
                active_target_weights[inst] = order.target_weight
                current_gross_notional += notional
                trade_seq += 1
                trades.append(
                    PortfolioTrade(
                        trade_id=f"{self.strategy_id}:{trade_seq}:{inst}:{day.isoformat()}",
                        portfolio_id=market_data.portfolio_id,
                        strategy_id=self.strategy_id,
                        instrument=inst,
                        decision_date=order.decision_date,
                        execution_date=day,
                        side=side,
                        quantity_delta=qty_delta,
                        execution_price=fill_price,
                        notional=notional,
                        fee_amount=fee,
                        slippage_amount=slip,
                        reason=order.reason,
                    )
                )
                session_turnover_notional += notional
                session_cost += fee + slip

            # Step 3: Update holding session counts for tradable open positions at session close.
            for inst, pos in positions.items():
                if session.assets[inst].tradable:
                    pos.holding_sessions += 1

            # Step 4: Mark to market at session close.
            total_equity = _current_equity(session.assets, use_exec=False)
            pos_states: dict[str, PositionState] = {}
            gross_exp = 0.0
            net_exp = 0.0
            for inst in instruments:
                pos = positions.get(inst)
                val_price = session.assets[inst].valuation_price
                if pos is not None and val_price is not None and total_equity > 0:
                    signed_notional = pos.quantity * val_price
                    w_actual = signed_notional / total_equity
                else:
                    w_actual = 0.0
                if pos is None:
                    active_target_weights[inst] = 0.0
                if inst in pending:
                    effective_target = pending[inst].target_weight
                else:
                    effective_target = active_target_weights[inst]
                gross_exp += abs(w_actual)
                net_exp += w_actual
                pos_states[inst] = PositionState(
                    instrument=inst,
                    quantity=pos.quantity if pos is not None else 0.0,
                    market_price=val_price,
                    target_weight=effective_target,
                    actual_weight=w_actual,
                    entry_price=pos.entry_price if pos is not None else None,
                    entry_date=pos.entry_date if pos is not None else None,
                    holding_sessions=pos.holding_sessions if pos is not None else 0,
                )

            # Step 5: Close-confirmed exit evaluation & new entry Allocation Policy for next session.
            decision_targets: dict[str, float] = {}
            decision_reasons: dict[str, str] = {}
            committed_gross = 0.0
            entry_candidates: dict[str, float] = {}

            for inst in instruments:
                st = session.assets[inst]
                sig_dir = _extract_signal_direction(
                    st,
                    allow_short=policy.allow_short,
                    thresholds=policy.per_instrument_thresholds,
                )
                pos = positions.get(inst)
                if pos is not None:
                    if inst in pending and pending[inst].action == "exit":
                        decision_targets[inst] = 0.0
                        decision_reasons[inst] = pending[inst].reason
                        continue
                    exit_reason: str | None = None
                    val_price = st.valuation_price
                    if exec_cfg.take_profit_pct is not None and val_price is not None:
                        ret = (
                            (val_price - pos.entry_price) / pos.entry_price
                            if pos.quantity > 0
                            else (pos.entry_price - val_price) / pos.entry_price
                        )
                        if ret >= exec_cfg.take_profit_pct:
                            exit_reason = "take_profit_exit"
                    if (
                        exit_reason is None
                        and exec_cfg.max_holding_periods is not None
                        and (
                            (
                                exec_cfg.holding_unit == "trading_sessions"
                                and pos.holding_sessions >= exec_cfg.max_holding_periods
                            )
                            or (
                                exec_cfg.holding_unit == "calendar_days"
                                and (day - pos.entry_date).days
                                >= exec_cfg.max_holding_periods
                            )
                        )
                    ):
                        exit_reason = "max_holding_exit"
                    if exit_reason is None and sig_dir is not None:
                        pos_sign = 1 if pos.quantity > 0 else -1
                        if sig_dir == -pos_sign:
                            exit_reason = "reversal_exit"

                    if exit_reason is not None:
                        pending[inst] = _PendingOrder(
                            instrument=inst,
                            decision_date=day,
                            action="exit",
                            target_weight=0.0,
                            reason=exit_reason,
                        )
                        decision_targets[inst] = 0.0
                        decision_reasons[inst] = exit_reason
                    else:
                        w_held = pos_states[inst].actual_weight
                        committed_gross += abs(w_held)
                        decision_targets[inst] = w_held
                        decision_reasons[inst] = "hold_position"
                else:
                    if inst in pending:
                        # Already queued for deferred entry
                        committed_gross += abs(pending[inst].target_weight)
                        decision_targets[inst] = pending[inst].target_weight
                        decision_reasons[inst] = "pending_entry_deferred"
                        continue
                    if sig_dir is not None:
                        raw_w = min(
                            policy.target_weight_per_signal, policy.max_single_weight
                        )
                        entry_candidates[inst] = float(sig_dir) * raw_w
                    else:
                        decision_targets[inst] = 0.0
                        decision_reasons[inst] = f"flat_{st.signal_status}"

            remaining_budget = max(0.0, policy.max_gross_exposure - committed_gross)
            allocated_entries = _resolve_competition(
                entry_candidates, remaining_budget, policy
            )
            for inst in entry_candidates:
                if inst in allocated_entries and abs(allocated_entries[inst]) > 1e-12:
                    w = allocated_entries[inst]
                    pending[inst] = _PendingOrder(
                        instrument=inst,
                        decision_date=day,
                        action="enter",
                        target_weight=w,
                        reason="signal_entry",
                    )
                    decision_targets[inst] = w
                    decision_reasons[inst] = "signal_entry_scheduled"
                else:
                    decision_targets[inst] = 0.0
                    decision_reasons[inst] = "capital_or_exposure_constrained"

            decisions.append(
                PortfolioDecision(
                    decision_id=f"{self.strategy_id}:dec:{day.isoformat()}",
                    portfolio_id=market_data.portfolio_id,
                    strategy_id=self.strategy_id,
                    decision_date=day,
                    target_weights=decision_targets,
                    reasons=decision_reasons,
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
                    collateral_reserved=collateral_reserved,
                    positions=pos_states,
                    gross_exposure=gross_exp,
                    net_exposure=net_exp,
                    total_equity=total_equity,
                    turnover=turnover,
                    transaction_cost=session_cost,
                    currency=market_data.currency,
                    max_gross_exposure=max(policy.max_gross_exposure, gross_exp),
                    diagnostics={
                        "policy_max_gross_exposure": policy.max_gross_exposure,
                        "holding_unit": exec_cfg.holding_unit,
                    },
                )
            )

        resolved_method_id = (
            next(iter(method_ids))
            if len(method_ids) == 1
            else ("mixed_methods" if method_ids else None)
        )
        resolved_variant_id = next(iter(variant_ids)) if len(variant_ids) == 1 else None
        return PortfolioResultBatch(
            portfolio_id=market_data.portfolio_id,
            strategy_id=self.strategy_id,
            initial_capital=self.initial_capital,
            currency=market_data.currency,
            periods_per_year=market_data.periods_per_year,
            decisions=tuple(decisions),
            trades=tuple(trades),
            snapshots=tuple(snapshots),
            method_id=resolved_method_id,
            variant_id=resolved_variant_id,
            assumptions={
                "execution_timing": "close_confirmed_next_tradable_session",
                "execution_price_semantics": exec_cfg.execution_price_semantics,
                "intraday_ohlc_take_profit": False,
                "holding_unit": exec_cfg.holding_unit,
                "max_holding_periods": exec_cfg.max_holding_periods,
                "take_profit_pct": exec_cfg.take_profit_pct,
                "max_gross_exposure": policy.max_gross_exposure,
                "max_single_weight": policy.max_single_weight,
                "allow_short": policy.allow_short,
                "short_collateral_ratio": 1.0,
                "competition_rule": policy.competition_rule,
                "flip_on_reversal": policy.flip_on_reversal,
                "fee_bps": exec_cfg.fee_bps,
                "slippage_bps": exec_cfg.slippage_bps,
                "short_borrow_and_dividend_compensation": "not_modeled_simulation",
                "tradability_verified": False,
            },
        )


def _equity_from_state(
    cash: float,
    positions: Mapping[str, _OpenPosition],
    session_assets: Mapping[str, AlignedAssetState],
    *,
    use_exec: bool = False,
) -> float:
    total = cash
    for inst, pos in positions.items():
        st = session_assets[inst]
        price = (
            st.execution_price
            if use_exec and st.execution_price is not None
            else st.valuation_price
        )
        if price is None:
            price = pos.entry_price
        total += pos.quantity * price
    return total


def _execute_target_weight_rebalance(
    *,
    strategy_id: str,
    portfolio_id: str,
    day: date,
    instruments: list[str],
    session_assets: Mapping[str, AlignedAssetState],
    positions: dict[str, _OpenPosition],
    cash: float,
    tradable_cash: float,
    pending_targets: Mapping[str, float],
    pending_decision_date: date,
    pending_reason: str,
    max_gross_exposure: float,
    rebalance_tolerance: float,
    exec_cfg: ExecutionConfig,
    trade_seq: int,
    trades: list[PortfolioTrade],
    defer_on_weight_drift: bool,
) -> tuple[float, float, int, float, float, bool]:
    """Execute sell-before-buy target-weight rebalance strictly within tradable_cash."""
    deferred = False
    session_turnover_notional = 0.0
    session_cost = 0.0
    retained_cash = max(0.0, cash - tradable_cash)
    eq_exec = _equity_from_state(
        tradable_cash, positions, session_assets, use_exec=True
    )
    deltas: dict[str, float] = {}
    for inst in instruments:
        tgt_w = pending_targets.get(inst, 0.0)
        tgt_dollars = tgt_w * eq_exec
        pos = positions.get(inst)
        if pos is not None:
            st = session_assets[inst]
            px = (
                st.execution_price
                if st.execution_price is not None
                else (st.valuation_price or pos.entry_price)
            )
            cur_dollars = pos.quantity * px
        else:
            cur_dollars = 0.0
        deltas[inst] = tgt_dollars - cur_dollars

    # Phase A: Sells first
    for inst in instruments:
        delta = deltas[inst]
        if delta >= -1e-9 or inst not in positions:
            continue
        st = session_assets[inst]
        if not st.tradable or st.execution_price is None:
            deferred = True
            continue
        pos = positions[inst]
        fill_price = st.execution_price
        tgt_w = pending_targets.get(inst, 0.0)
        if tgt_w <= 1e-12:
            sell_qty = pos.quantity
            sell_notional = sell_qty * fill_price
        else:
            sell_notional = min(-delta, pos.quantity * fill_price)
            sell_qty = sell_notional / fill_price
        if sell_notional <= 1e-9:
            continue
        cost_cfg = exec_cfg.cost_for(inst)
        fee, tax, slip = cost_cfg.compute_trade_costs(sell_notional, "sell")
        net_proceeds = sell_notional - (fee + tax + slip)
        if tradable_cash + net_proceeds < -1e-9:
            deferred = True
            continue
        cash += net_proceeds
        tradable_cash += net_proceeds
        if abs(cash) < 1e-9:
            cash = 0.0
        if abs(tradable_cash) < 1e-9:
            tradable_cash = 0.0
        remaining_qty = pos.quantity - sell_qty
        if remaining_qty <= 1e-9 or tgt_w <= 1e-12:
            positions.pop(inst, None)
        else:
            pos.quantity = remaining_qty
        trade_seq += 1
        trades.append(
            PortfolioTrade(
                trade_id=f"{strategy_id}:{trade_seq}:{inst}:{day.isoformat()}",
                portfolio_id=portfolio_id,
                strategy_id=strategy_id,
                instrument=inst,
                decision_date=pending_decision_date,
                execution_date=day,
                side="sell",
                quantity_delta=-sell_qty,
                execution_price=fill_price,
                notional=sell_notional,
                fee_amount=fee,
                slippage_amount=slip,
                tax_amount=tax,
                reason=pending_reason,
            )
        )
        session_turnover_notional += sell_notional
        session_cost += fee + tax + slip

    # Phase B: Buys second, sized strictly within tradable_cash & exposure caps
    buy_requests: list[tuple[str, float, float]] = []
    for inst in instruments:
        delta = deltas[inst]
        if delta <= 1e-9:
            continue
        st = session_assets[inst]
        if not st.tradable or st.execution_price is None:
            deferred = True
            continue
        buy_requests.append((inst, delta, st.execution_price))

    total_desired_buy = sum(req[1] for req in buy_requests)
    if buy_requests and tradable_cash > 1e-9 and total_desired_buy > 1e-9:
        cash_pool = tradable_cash
        for inst, desired_notional, fill_price in buy_requests:
            if tradable_cash <= 1e-9:
                break
            cost_cfg = exec_cfg.cost_for(inst)
            share = desired_notional / total_desired_buy
            budget = min(desired_notional, cash_pool * share, tradable_cash)
            max_affordable = cost_cfg.max_affordable_buy_notional(tradable_cash)
            buy_notional = min(
                cost_cfg.max_affordable_buy_notional(budget), max_affordable
            )
            eq_before = _equity_from_state(
                cash, positions, session_assets, use_exec=True
            )
            gross_before = eq_before - cash
            low, high = 0.0, buy_notional
            for _ in range(60):
                candidate = (low + high) / 2
                fee_candidate, tax_candidate, slip_candidate = (
                    cost_cfg.compute_trade_costs(candidate, "buy")
                )
                if gross_before + candidate <= max_gross_exposure * (
                    eq_before - fee_candidate - tax_candidate - slip_candidate
                ):
                    low = candidate
                else:
                    high = candidate
            if defer_on_weight_drift and low + 1e-7 < buy_notional:
                deferred = True
            buy_notional = low
            if buy_notional <= 1e-7:
                continue
            fee, tax, slip = cost_cfg.compute_trade_costs(buy_notional, "buy")
            total_spend = buy_notional + fee + tax + slip
            if total_spend > tradable_cash + 1e-9:
                continue
            buy_qty = buy_notional / fill_price
            cash -= total_spend
            tradable_cash -= total_spend
            if abs(cash) < 1e-9:
                cash = 0.0
            if abs(tradable_cash) < 1e-9:
                tradable_cash = 0.0
            if inst in positions:
                pos = positions[inst]
                total_qty = pos.quantity + buy_qty
                pos.entry_price = (
                    pos.quantity * pos.entry_price + buy_qty * fill_price
                ) / total_qty
                pos.quantity = total_qty
            else:
                positions[inst] = _OpenPosition(
                    instrument=inst,
                    quantity=buy_qty,
                    entry_price=fill_price,
                    entry_date=day,
                    collateral=0.0,
                    holding_sessions=0,
                )
            trade_seq += 1
            trades.append(
                PortfolioTrade(
                    trade_id=f"{strategy_id}:{trade_seq}:{inst}:{day.isoformat()}",
                    portfolio_id=portfolio_id,
                    strategy_id=strategy_id,
                    instrument=inst,
                    decision_date=pending_decision_date,
                    execution_date=day,
                    side="buy",
                    quantity_delta=buy_qty,
                    execution_price=fill_price,
                    notional=buy_notional,
                    fee_amount=fee,
                    slippage_amount=slip,
                    tax_amount=tax,
                    reason=pending_reason,
                )
            )
            session_turnover_notional += buy_notional
            session_cost += fee + tax + slip

    if defer_on_weight_drift:
        eq_after = _equity_from_state(
            cash - retained_cash if retained_cash > 0 else cash,
            positions,
            session_assets,
            use_exec=True,
        )
        if eq_after > 0:
            tolerance = max(rebalance_tolerance, 1e-8)
            for inst in instruments:
                pos = positions.get(inst)
                state = session_assets[inst]
                px = state.execution_price or state.valuation_price
                value = pos.quantity * (px or pos.entry_price) if pos else 0.0
                if abs(value / eq_after - pending_targets.get(inst, 0.0)) > tolerance:
                    deferred = True
                    break

    return (
        cash,
        tradable_cash,
        trade_seq,
        session_turnover_notional,
        session_cost,
        deferred,
    )


def run_independent_static_allocation(
    strategy_id: str,
    weights: Mapping[str, float],
    market_data: PortfolioMarketData,
    window: CommonEvaluationWindow,
    initial_capital: float,
    cash_flow_schedule: CashFlowScheduleConfig | None,
    execution_config: ExecutionConfig,
) -> PortfolioResultBatch:
    """Compose independently funded B&H sleeves without rebalancing or cash transfers."""
    positive_weights = {
        inst: float(weight) for inst, weight in weights.items() if weight > 0.0
    }
    if not positive_weights:
        raise ContractValidationError(
            "independent static allocation requires at least one positive weight"
        )
    if sum(positive_weights.values()) > 1.0 + 1e-9:
        raise ContractValidationError(
            "independent static allocation cannot exceed available funding"
        )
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
        for inst, weight in positive_weights.items()
    }
    residual_weight = max(0.0, 1.0 - sum(positive_weights.values()))
    instruments = tuple(sleeves)
    snapshots = []
    decisions = []
    cumulative_residual_cash = initial_capital * residual_weight
    for rows in zip(*(res.snapshots for res in sleeves.values()), strict=True):
        day = rows[0].session_date
        if any(row.session_date != day for row in rows):
            raise ContractValidationError("static sleeve session mismatch")
        sleeve_cf = sum(row.external_cash_flow for row in rows)
        if residual_weight > 1e-12 and cash_flow_schedule is not None:
            total_sleeve_weight = sum(positive_weights.values())
            total_day_cf = (
                sleeve_cf / total_sleeve_weight if total_sleeve_weight > 0 else 0.0
            )
            residual_cf = total_day_cf * residual_weight
        else:
            residual_cf = 0.0
        cumulative_residual_cash += residual_cf
        cash = sum(row.cash for row in rows) + cumulative_residual_cash
        equity = sum(row.total_equity for row in rows) + cumulative_residual_cash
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
        invested = (
            sum(row.cumulative_invested_capital or 0.0 for row in rows)
            + cumulative_residual_cash
        )
        snapshots.append(
            replace(
                rows[0],
                snapshot_id=f"{strategy_id}:{market_data.portfolio_id}:{day}",
                strategy_id=strategy_id,
                cash=cash,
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
                external_cash_flow=sleeve_cf + residual_cf,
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


class RegimeAllocationStrategy:
    """Regime-based multi-asset target-weight strategy with cash flows and cost accounting."""

    def __init__(
        self,
        *,
        strategy_id: str = "regime_allocation_strategy",
        initial_capital: float = 100000.0,
        allocation_config: RegimeAllocationConfig,
        execution_config: ExecutionConfig | None = None,
        cash_flow_schedule: CashFlowScheduleConfig | None = None,
    ) -> None:
        if not strategy_id.strip():
            raise ContractValidationError("strategy_id must be nonempty")
        self.strategy_id = strategy_id
        self.initial_capital = _finite(initial_capital, "initial_capital")
        if self.initial_capital <= 0:
            raise ContractValidationError("initial_capital must be positive")
        if not isinstance(allocation_config, RegimeAllocationConfig):
            raise ContractValidationError(
                "allocation_config must be a RegimeAllocationConfig"
            )
        self.allocation_config = allocation_config
        self.execution_config = execution_config or ExecutionConfig()
        self.cash_flow_schedule = cash_flow_schedule

    def run(
        self,
        market_data: PortfolioMarketData,
        window: CommonEvaluationWindow,
        predictions: Mapping[str, PredictionBatch] | None = None,
    ) -> PortfolioResultBatch:
        if predictions:
            raise ContractValidationError(
                "RegimeAllocationStrategy does not consume PredictionBatch signals"
            )
        sig_inst = self.allocation_config.detector_config.signal_instrument
        if sig_inst not in market_data.assets:
            raise ContractValidationError(
                f"signal_instrument {sig_inst!r} not found in PortfolioMarketData.assets"
            )

        exec_cfg = self.execution_config
        _validate_accounting_semantics(market_data, exec_cfg, window.end)

        aligned = align_portfolio_sessions(
            market_data, window, apply_splits=exec_cfg.apply_splits
        )
        instruments = sorted(market_data.assets)
        for regime_id, weights in self.allocation_config.regime_weights.items():
            unknown = set(weights) - set(instruments)
            if unknown:
                raise ContractValidationError(
                    f"regime_weights[{regime_id!r}] references unknown instruments: {sorted(unknown)}"
                )

        session_dates = tuple(s.session_date for s in aligned)
        detector = MarketRegimeDetector(self.allocation_config.detector_config)
        regime_series = detector.detect(
            market_data.assets[sig_inst], sessions=session_dates
        )
        regime_by_date = {obs.session_date: obs for obs in regime_series}
        contribution_dates = _resolve_contribution_dates(
            session_dates, self.cash_flow_schedule
        )
        contribution_amount = (
            self.cash_flow_schedule.contribution_amount
            if self.cash_flow_schedule is not None
            else 0.0
        )

        cash = self.initial_capital
        cumulative_invested = self.initial_capital
        positions: dict[str, _OpenPosition] = {}
        active_target_weights: dict[str, float] = {inst: 0.0 for inst in instruments}
        pending_targets: dict[str, float] | None = None
        pending_decision_date: date | None = None
        pending_reason: str = ""
        prev_regime_id: str | None = None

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
                cumulative_invested += session_cf

            # 2. Corporate actions (splits & dividends)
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

            # 3. Execute pending target-weight rebalance (sells before buys)
            deferred = False
            if pending_targets is not None and pending_decision_date is not None:
                active_target_weights = {
                    inst: float(pending_targets.get(inst, 0.0)) for inst in instruments
                }
                (
                    cash,
                    _,
                    trade_seq,
                    session_turnover_notional,
                    session_cost,
                    deferred,
                ) = _execute_target_weight_rebalance(
                    strategy_id=self.strategy_id,
                    portfolio_id=market_data.portfolio_id,
                    day=day,
                    instruments=instruments,
                    session_assets=session.assets,
                    positions=positions,
                    cash=cash,
                    tradable_cash=cash,
                    pending_targets=pending_targets,
                    pending_decision_date=pending_decision_date,
                    pending_reason=pending_reason,
                    max_gross_exposure=self.allocation_config.max_gross_exposure,
                    rebalance_tolerance=self.allocation_config.rebalance_tolerance,
                    exec_cfg=exec_cfg,
                    trade_seq=trade_seq,
                    trades=trades,
                    defer_on_weight_drift=True,
                )
                if not deferred:
                    pending_targets = None
                    pending_decision_date = None
                    pending_reason = ""

            # 4. Update holding sessions
            if session_idx > 0:
                for inst, pos in positions.items():
                    if session.assets[inst].tradable and pos.entry_date < day:
                        pos.holding_sessions += 1

            # 5. Mark to market at session close
            total_equity = _equity_from_state(
                cash, positions, session.assets, use_exec=False
            )
            pos_states: dict[str, PositionState] = {}
            gross_exp = 0.0
            net_exp = 0.0
            for inst in instruments:
                pos = positions.get(inst)
                val_price = session.assets[inst].valuation_price
                w_actual = (
                    (pos.quantity * val_price) / total_equity
                    if pos is not None and val_price is not None and total_equity > 0
                    else 0.0
                )
                gross_exp += abs(w_actual)
                net_exp += w_actual
                pos_states[inst] = PositionState(
                    instrument=inst,
                    quantity=pos.quantity if pos is not None else 0.0,
                    market_price=val_price,
                    target_weight=active_target_weights[inst],
                    actual_weight=w_actual,
                    entry_price=pos.entry_price if pos is not None else None,
                    entry_date=pos.entry_date if pos is not None else None,
                    holding_sessions=pos.holding_sessions if pos is not None else 0,
                )

            # 6. Close-confirmed regime evaluation & next-session allocation decision
            reg_obs = regime_by_date[day]
            raw_targets = self.allocation_config.regime_weights.get(
                reg_obs.regime_id, {}
            )
            target_weights = {
                inst: float(raw_targets.get(inst, 0.0)) for inst in instruments
            }

            regime_changed = reg_obs.regime_id != prev_regime_id
            cash_deployed = (
                session_cf > 0.0
                and (
                    self.cash_flow_schedule is None
                    or self.cash_flow_schedule.invest_on_contribution
                )
            ) or (session_div > 0.0 and exec_cfg.dividend_mode == "reinvest")

            needs_rebalance = False
            reason_code = f"regime:{reg_obs.regime_id}:hold"
            if regime_changed:
                needs_rebalance = any(
                    abs(target_weights[inst] - pos_states[inst].actual_weight) > 1e-9
                    for inst in instruments
                )
                reason_code = f"regime:{reg_obs.regime_id}:transition"
                if not needs_rebalance:
                    pending_targets = None
                    pending_decision_date = None
                    pending_reason = ""
                    active_target_weights = dict(target_weights)
            elif cash_deployed and any(w > 1e-9 for w in target_weights.values()):
                needs_rebalance = True
                reason_code = f"regime:{reg_obs.regime_id}:cash_inflow"
            elif deferred:
                reason_code = f"regime:{reg_obs.regime_id}:deferred_retry"

            if needs_rebalance:
                pending_targets = target_weights
                pending_decision_date = day
                pending_reason = reason_code
            prev_regime_id = reg_obs.regime_id

            decisions.append(
                PortfolioDecision(
                    decision_id=f"{self.strategy_id}:dec:{day.isoformat()}",
                    portfolio_id=market_data.portfolio_id,
                    strategy_id=self.strategy_id,
                    decision_date=day,
                    target_weights=target_weights,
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
                    max_gross_exposure=max(
                        self.allocation_config.max_gross_exposure, gross_exp
                    ),
                    diagnostics={
                        "regime_id": reg_obs.regime_id,
                        "above_count": reg_obs.above_count,
                        "is_warmup": reg_obs.is_warmup,
                        "signal_available": reg_obs.signal_available,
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
                "execution_timing": "close_confirmed_next_tradable_session",
                "execution_price_semantics": exec_cfg.execution_price_semantics,
                "signal_instrument": sig_inst,
                "max_gross_exposure": self.allocation_config.max_gross_exposure,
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


REBALANCE_FREQUENCIES = ("none", "monthly", "quarterly", "semiannual", "annual")
REBALANCE_TIMINGS = ("auto", "period_end_close", "causal_period_boundary")


def _calendar_period_key(day: date, frequency: str) -> tuple[int, ...]:
    if frequency == "monthly":
        return (day.year, day.month)
    if frequency == "quarterly":
        return (day.year, (day.month - 1) // 3 + 1)
    if frequency == "semiannual":
        return (day.year, (day.month - 1) // 6 + 1)
    if frequency == "annual":
        return (day.year,)
    raise ContractValidationError(f"unsupported rebalance_frequency {frequency!r}")


@dataclass(frozen=True, slots=True)
class PeriodicRebalanceConfig:
    """Configuration for fixed-target-weight periodic portfolio rebalancing (SP-059)."""

    target_weights: Mapping[str, float]
    rebalance_frequency: str = "monthly"
    max_gross_exposure: float = 1.0
    rebalance_tolerance: float = 0.0
    rebalance_timing: str = "auto"

    def __post_init__(self) -> None:
        if not isinstance(self.target_weights, Mapping) or not self.target_weights:
            raise ContractValidationError("target_weights must be a non-empty mapping")
        if self.rebalance_frequency not in REBALANCE_FREQUENCIES:
            raise ContractValidationError(
                f"rebalance_frequency must be one of {REBALANCE_FREQUENCIES}"
            )
        if self.rebalance_timing not in REBALANCE_TIMINGS:
            raise ContractValidationError(
                f"rebalance_timing must be one of {REBALANCE_TIMINGS}"
            )
        mg = _finite(self.max_gross_exposure, "max_gross_exposure")
        tol = _finite(self.rebalance_tolerance, "rebalance_tolerance")
        if mg <= 0.0:
            raise ContractValidationError("max_gross_exposure must be positive")
        if tol < 0.0:
            raise ContractValidationError("rebalance_tolerance must be nonnegative")
        cleaned: dict[str, float] = {}
        total_w = 0.0
        for inst, raw_w in self.target_weights.items():
            if not isinstance(inst, str) or not inst.strip():
                raise ContractValidationError(
                    "target_weights keys must be non-empty strings"
                )
            w_val = _finite(raw_w, f"target_weights[{inst!r}]")
            if w_val < 0.0:
                raise ContractValidationError(
                    f"target_weights[{inst!r}] must be nonnegative"
                )
            cleaned[inst] = w_val
            total_w += w_val
        if total_w > mg + 1e-9:
            raise ContractValidationError(
                f"target_weights sum {total_w} exceeds max_gross_exposure {mg}"
            )
        object.__setattr__(self, "target_weights", cleaned)
        object.__setattr__(self, "max_gross_exposure", mg)
        object.__setattr__(self, "rebalance_tolerance", tol)


class PeriodicRebalanceStrategy:
    """Fixed-target-weight multi-asset strategy with calendar periodic rebalancing (SP-059)."""

    def __init__(
        self,
        *,
        strategy_id: str = "periodic_rebalance_strategy",
        initial_capital: float = 100000.0,
        allocation_config: PeriodicRebalanceConfig,
        execution_config: ExecutionConfig | None = None,
        cash_flow_schedule: CashFlowScheduleConfig | None = None,
    ) -> None:
        if not isinstance(strategy_id, str) or not strategy_id.strip():
            raise ContractValidationError("strategy_id must be nonempty")
        self.strategy_id = strategy_id
        self.initial_capital = _finite(initial_capital, "initial_capital")
        if self.initial_capital <= 0.0:
            raise ContractValidationError("initial_capital must be positive")
        if not isinstance(allocation_config, PeriodicRebalanceConfig):
            raise ContractValidationError(
                "allocation_config must be a PeriodicRebalanceConfig"
            )
        self.allocation_config = allocation_config
        self.execution_config = execution_config or ExecutionConfig()
        self.cash_flow_schedule = cash_flow_schedule

    def run(
        self,
        market_data: PortfolioMarketData,
        window: CommonEvaluationWindow,
        predictions: Mapping[str, PredictionBatch] | None = None,
    ) -> PortfolioResultBatch:
        if predictions:
            raise ContractValidationError(
                "PeriodicRebalanceStrategy does not consume PredictionBatch signals"
            )
        instruments = sorted(market_data.assets)
        unknown = set(self.allocation_config.target_weights) - set(instruments)
        if unknown:
            raise ContractValidationError(
                f"target_weights references unknown instruments: {sorted(unknown)}"
            )
        target_weights = {
            inst: float(self.allocation_config.target_weights.get(inst, 0.0))
            for inst in instruments
        }
        exec_cfg = self.execution_config
        freq = self.allocation_config.rebalance_frequency

        if freq == "none":
            return run_independent_static_allocation(
                self.strategy_id,
                target_weights,
                market_data,
                window,
                self.initial_capital,
                self.cash_flow_schedule,
                exec_cfg,
            )

        if (
            self.allocation_config.rebalance_timing == "period_end_close"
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
            if self.allocation_config.rebalance_timing == "auto"
            else self.allocation_config.rebalance_timing
        )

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

            # 3a. Initial capital deployment on each instrument's first tradable session
            for inst in instruments:
                if inst in entered:
                    continue
                weight = target_weights[inst]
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

            # 3b. Execute pending rebalance OR pending buy-only cash inflows
            deferred = False
            rebalance_handled_today = False
            if pending_targets is not None and pending_decision_date is not None:
                # Pending rebalance deploys all tradable_cash including any uninvested inflows.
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
                    max_gross_exposure=self.allocation_config.max_gross_exposure,
                    rebalance_tolerance=self.allocation_config.rebalance_tolerance,
                    exec_cfg=exec_cfg,
                    trade_seq=trade_seq,
                    trades=trades,
                    defer_on_weight_drift=False,
                )
                session_turnover_notional += rebal_turnover
                session_cost += rebal_cost
                rebalance_handled_today = True
                if not deferred:
                    pending_targets = None
                    pending_decision_date = None
                    pending_reason = ""
            elif tradable_cash > 1e-9:
                # Non-rebalance day: buy-only deployment of queued inflows without selling overweight holdings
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
            for inst in instruments:
                pos = positions.get(inst)
                val_price = session.assets[inst].valuation_price
                pos_val = (
                    pos.quantity * val_price
                    if pos is not None and val_price is not None
                    else 0.0
                )
                w_actual = pos_val / total_equity if total_equity > 0 else 0.0
                alloc_weights[inst] = (
                    pos_val / allocatable_equity if allocatable_equity > 0 else 0.0
                )
                gross_exp += abs(w_actual)
                net_exp += w_actual
                pos_states[inst] = PositionState(
                    instrument=inst,
                    quantity=pos.quantity if pos is not None else 0.0,
                    market_price=val_price,
                    target_weight=target_weights[inst],
                    actual_weight=w_actual,
                    entry_price=pos.entry_price if pos is not None else None,
                    entry_date=pos.entry_date if pos is not None else None,
                    holding_sessions=pos.holding_sessions if pos is not None else 0,
                )

            # 6. Close-confirmed rebalance schedule & inflow queueing
            if resolved_timing == "period_end_close":
                is_rebalance_day = session_idx + 1 < len(
                    aligned
                ) and _calendar_period_key(
                    aligned[session_idx + 1].session_date, freq
                ) != _calendar_period_key(day, freq)
            else:
                is_rebalance_day = session_idx > 0 and _calendar_period_key(
                    day, freq
                ) != _calendar_period_key(aligned[session_idx - 1].session_date, freq)

            deploy_amount = (
                session_cf
                if (
                    self.cash_flow_schedule is None
                    or self.cash_flow_schedule.invest_on_contribution
                )
                else 0.0
            ) + (session_div if exec_cfg.dividend_mode == "reinvest" else 0.0)

            reason_code = "hold_no_rebalance"
            if is_rebalance_day:
                tol = max(self.allocation_config.rebalance_tolerance, 1e-9)
                needs_rebalance = any(
                    abs(target_weights[inst] - alloc_weights[inst]) > tol
                    for inst in instruments
                ) or (
                    deploy_amount > 0.0
                    and any(w > 0.0 for w in target_weights.values())
                )
                if pending_targets is not None:
                    # Fixed targets are unchanged across periods. An outstanding
                    # rebalance retains its original decision date until completion.
                    reason_code = f"periodic_rebalance:{freq}:deferred_retry"
                elif needs_rebalance:
                    pending_targets = dict(target_weights)
                    pending_decision_date = day
                    pending_reason = f"periodic_rebalance:{freq}"
                    for queue in pending_inflows.values():
                        queue.clear()
                    reason_code = pending_reason
                elif deferred:
                    reason_code = f"periodic_rebalance:{freq}:deferred_retry"
                else:
                    reason_code = f"periodic_rebalance:{freq}:within_tolerance"
            else:
                if (
                    deploy_amount > 0.0
                    and not rebalance_handled_today
                    and pending_targets is None
                    and any(w > 0.0 for w in target_weights.values())
                ):
                    for inst, weight in target_weights.items():
                        if weight > 0.0:
                            pending_inflows[inst].append((day, deploy_amount * weight))
                    reason_code = "cash_inflow_buy_only"
                elif deferred or pending_targets is not None:
                    reason_code = f"periodic_rebalance:{freq}:deferred_retry"
                elif rebalance_handled_today:
                    reason_code = "hold_after_rebalance"

            pending_inflow_cash = sum(
                amt for queue in pending_inflows.values() for _, amt in queue
            )
            decisions.append(
                PortfolioDecision(
                    decision_id=f"{self.strategy_id}:dec:{day.isoformat()}",
                    portfolio_id=market_data.portfolio_id,
                    strategy_id=self.strategy_id,
                    decision_date=day,
                    target_weights=target_weights,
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
                    max_gross_exposure=max(
                        self.allocation_config.max_gross_exposure, gross_exp
                    ),
                    diagnostics={
                        "rebalance_frequency": freq,
                        "rebalance_timing": resolved_timing,
                        "retained_dividend_cash": retained_dividend_cash,
                        "pending_inflow_cash": pending_inflow_cash,
                        "tradable_cash": tradable_cash,
                        "allocatable_equity": allocatable_equity,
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
                "rebalance_frequency": freq,
                "rebalance_timing": resolved_timing,
                "calendar_mode": (
                    "observed_union_exploratory"
                    if market_data.calendar_id == "observed-union"
                    else "explicit_calendar"
                ),
                "execution_timing": "close_confirmed_next_tradable_session",
                "execution_price_semantics": exec_cfg.execution_price_semantics,
                "target_weights": target_weights,
                "max_gross_exposure": self.allocation_config.max_gross_exposure,
                "rebalance_tolerance": self.allocation_config.rebalance_tolerance,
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
