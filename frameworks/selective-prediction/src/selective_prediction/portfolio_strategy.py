"""Multi-asset Allocation Policy, execution simulation, and portfolio accounting."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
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


def _finite(value: float, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractValidationError(f"{field} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ContractValidationError(f"{field} must be finite")
    return result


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
        if fee < 0 or slip < 0 or (fee + slip) >= 10000:
            raise ContractValidationError(
                "fee_bps and slippage_bps must be nonnegative and sum to < 10000"
            )
        if self.intraday_ohlc_take_profit:
            raise ContractValidationError(
                "intraday OHLC take-profit requires separate gap/bar-ambiguity contract approval"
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
        aligned = align_portfolio_sessions(market_data, window)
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

        fee_rate = self.fee_bps / 10000.0
        slip_rate = self.slippage_bps / 10000.0
        cost_rate = fee_rate + slip_rate

        cash = self.initial_capital
        positions: dict[str, _OpenPosition] = {}
        entered: set[str] = set()
        decisions: list[PortfolioDecision] = []
        trades: list[PortfolioTrade] = []
        snapshots: list[PortfolioSnapshot] = []
        trade_seq = 0

        for session_idx, session in enumerate(aligned):
            day = session.session_date
            session_turnover_notional = 0.0
            session_cost = 0.0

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
                gross_budget = self.initial_capital * weight
                notional = gross_budget / (1.0 + cost_rate)
                fee = notional * fee_rate
                slip = notional * slip_rate
                if notional + fee + slip > cash + 1e-9:
                    notional = cash / (1.0 + cost_rate)
                    fee = notional * fee_rate
                    slip = notional * slip_rate
                qty = notional / state.execution_price
                cash -= notional + fee + slip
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
                        reason="initial_buy_and_hold",
                    )
                )
                session_turnover_notional += notional
                session_cost += fee + slip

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
                    target_weight=target_weights[inst]
                    if session_idx == 0
                    else w_actual,
                    actual_weight=w_actual,
                    entry_price=pos.entry_price if pos is not None else None,
                    entry_date=pos.entry_date if pos is not None else None,
                    holding_sessions=pos.holding_sessions if pos is not None else 0,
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
                    diagnostics={"rebalancing": "none"},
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
                "fee_bps": self.fee_bps,
                "slippage_bps": self.slippage_bps,
                "execution_assumption": "precommitted_initial_session_fill",
                "tradability_verified": False,
                "short_borrow_and_dividend_compensation": "not_applicable_long_only",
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
                gross_exp += abs(w_actual)
                net_exp += w_actual
                pos_states[inst] = PositionState(
                    instrument=inst,
                    quantity=pos.quantity if pos is not None else 0.0,
                    market_price=val_price,
                    target_weight=w_actual,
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
