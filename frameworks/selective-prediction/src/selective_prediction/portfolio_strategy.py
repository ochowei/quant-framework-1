"""Multi-asset portfolio strategies, allocation policies, and daily accounting."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from .contracts import (
    ContractValidationError,
    PortfolioResult,
    PortfolioResultBatch,
    PredictionBatch,
    SelectionStatus,
)
from .interfaces import PortfolioStrategy
from .portfolio_data import MultiAssetMarketData, align_multi_asset_sessions


def _finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not math.isfinite(value):
        raise ContractValidationError(f"{name} must be finite")
    return float(value)


@dataclass(frozen=True, slots=True)
class AllocationPolicy:
    """Internal allocation, sizing, risk-cap, and exit policy for SignalPortfolioStrategy."""

    max_gross_exposure: float = 1.0
    max_single_asset_weight: float = 1.0
    per_instrument_thresholds: Mapping[str, float] | None = None
    allow_short: bool = False
    take_profit_pct: Mapping[str, float] | None = None
    max_holding_sessions: int | None = None
    exit_on_reversal: bool = True
    reverse_immediately: bool = False

    def __post_init__(self) -> None:
        if _finite(self.max_gross_exposure, "max_gross_exposure") <= 0:
            raise ContractValidationError("max_gross_exposure must be positive")
        if _finite(self.max_single_asset_weight, "max_single_asset_weight") <= 0:
            raise ContractValidationError("max_single_asset_weight must be positive")
        if self.max_holding_sessions is not None and self.max_holding_sessions < 1:
            raise ContractValidationError("max_holding_sessions must be >= 1")


class MultiAssetBuyAndHoldStrategy(PortfolioStrategy):
    """Multi-asset Buy and Hold with configurable initial weights and no rebalancing."""

    def __init__(
        self,
        *,
        portfolio_id: str = "multi_asset_bh",
        strategy_id: str = "multi_asset_buy_and_hold",
        initial_capital: float = 100000.0,
        initial_weights: Mapping[str, float] | None = None,
        fee_bps: float = 0.0,
        currency: str | None = None,
    ) -> None:
        self.portfolio_id = portfolio_id
        self.strategy_id = strategy_id
        self.initial_capital = _finite(initial_capital, "initial_capital")
        if self.initial_capital <= 0:
            raise ContractValidationError("initial_capital must be positive")
        self.initial_weights = (
            dict(initial_weights) if initial_weights is not None else None
        )
        fee = _finite(fee_bps, "fee_bps") / 10000.0
        if not 0 <= fee < 1:
            raise ContractValidationError("fee_bps must be in [0, 10000)")
        self.fee = fee
        self.currency = currency

    def run(
        self,
        market_data: MultiAssetMarketData,
        predictions: Mapping[str, PredictionBatch] | None = None,
    ) -> PortfolioResultBatch:
        instruments = tuple(market_data.assets.keys())
        schedule = sorted(
            {
                obs.session_date
                for data in market_data.assets.values()
                for obs in data.observations
            }
        )
        if len(schedule) < 2:
            raise ContractValidationError("at least two sessions are required")

        if self.initial_weights is None:
            weights = {sym: 1.0 / len(instruments) for sym in instruments}
        else:
            if set(self.initial_weights) != set(instruments):
                raise ContractValidationError(
                    "initial_weights keys must match portfolio instruments"
                )
            weights = {
                sym: _finite(w, f"initial_weights[{sym}]")
                for sym, w in self.initial_weights.items()
            }
        if any(w < 0 for w in weights.values()) or sum(weights.values()) > 1.0 + 1e-12:
            raise ContractValidationError("invalid Buy and Hold initial_weights")

        aligned = align_multi_asset_sessions(market_data, schedule=schedule)
        first_session = schedule[0]
        first_row = aligned.sessions[first_session]
        if any(first_row[sym].price is None for sym in instruments):
            raise ContractValidationError(
                "all instruments must have valid prices on initial Buy and Hold session"
            )

        investable = self.initial_capital * (1.0 - self.fee)
        shares = {
            sym: (investable * weights[sym]) / float(first_row[sym].price)  # type: ignore[arg-type]
            for sym in instruments
        }
        cash = investable * max(0.0, 1.0 - sum(weights.values()))
        last_prices = {
            sym: float(first_row[sym].price)  # type: ignore[arg-type]
            for sym in instruments
        }

        results: list[PortfolioResult] = []
        previous_total = self.initial_capital
        for idx, session in enumerate(schedule):
            row = aligned.sessions[session]
            for sym in instruments:
                if row[sym].price is not None:
                    last_prices[sym] = float(row[sym].price)
            asset_values = {sym: shares[sym] * last_prices[sym] for sym in instruments}
            total_value = cash + sum(asset_values.values())
            actual_weights = {
                sym: asset_values[sym] / total_value if total_value > 0 else 0.0
                for sym in instruments
            }
            gross = sum(abs(w) for w in actual_weights.values())
            net = sum(actual_weights.values())
            turnover = sum(abs(w) for w in weights.values()) if idx == 0 else 0.0
            cost = self.initial_capital * self.fee if idx == 0 else 0.0
            realized_ret = (total_value / previous_total - 1.0) if idx > 0 else None
            target_end = schedule[min(idx + 1, len(schedule) - 1)]
            results.append(
                PortfolioResult(
                    result_id=f"{self.strategy_id}:{self.portfolio_id}:{session.isoformat()}",
                    portfolio_id=self.portfolio_id,
                    strategy_id=self.strategy_id,
                    decision_time=session,
                    target_end=target_end,
                    target_weights=weights if idx == 0 else actual_weights,
                    actual_weights=actual_weights,
                    gross_exposure=gross,
                    net_exposure=net,
                    max_gross_exposure=1.0,
                    turnover=turnover,
                    transaction_cost=cost,
                    cash_value=cash,
                    total_value=total_value,
                    realized_return=realized_ret,
                    currency=self.currency or market_data.currency,
                    diagnostics={
                        "execution_assumption": "initial_entry_close_no_rebalance",
                        "rebalance": False,
                    },
                )
            )
            previous_total = total_value
        return PortfolioResultBatch(tuple(results))


class SignalPortfolioStrategy(PortfolioStrategy):
    """Multi-asset PortfolioStrategy driven by compatible PredictionBatch signals."""

    def __init__(
        self,
        *,
        portfolio_id: str,
        strategy_id: str = "signal_portfolio",
        policy: AllocationPolicy | None = None,
        initial_capital: float = 100000.0,
        fee_bps: float = 0.0,
        slippage_bps: float = 0.0,
        currency: str | None = None,
    ) -> None:
        self.portfolio_id = portfolio_id
        self.strategy_id = strategy_id
        self.policy = policy or AllocationPolicy()
        self.initial_capital = _finite(initial_capital, "initial_capital")
        if self.initial_capital <= 0:
            raise ContractValidationError("initial_capital must be positive")
        self.fee_rate = _finite(fee_bps, "fee_bps") / 10000.0
        self.slippage_rate = _finite(slippage_bps, "slippage_bps") / 10000.0
        if not 0 <= self.fee_rate < 1 or not 0 <= self.slippage_rate < 1:
            raise ContractValidationError(
                "fee_bps and slippage_bps must be in [0, 10000)"
            )
        self.currency = currency

    def run(
        self,
        market_data: MultiAssetMarketData,
        predictions: Mapping[str, PredictionBatch] | None = None,
    ) -> PortfolioResultBatch:
        instruments = tuple(market_data.assets.keys())
        schedule: list[date] = sorted(
            {
                obs.session_date
                for data in market_data.assets.values()
                for obs in data.observations
            }
        )
        if len(schedule) < 2:
            raise ContractValidationError("at least two sessions are required")

        aligned = align_multi_asset_sessions(
            market_data, schedule=schedule, predictions=predictions
        )

        cash = self.initial_capital
        shares = {sym: 0.0 for sym in instruments}
        entry_price: dict[str, float | None] = {sym: None for sym in instruments}
        holding_sessions = {sym: 0 for sym in instruments}
        last_prices: dict[str, float | None] = {sym: None for sym in instruments}
        pending_targets: dict[str, float] | None = None
        results: list[PortfolioResult] = []
        previous_total = self.initial_capital

        for idx, session in enumerate(schedule):
            row = aligned.sessions[session]
            for sym in instruments:
                if row[sym].price is not None:
                    last_prices[sym] = float(row[sym].price)

            turnover = 0.0
            cost = 0.0
            if pending_targets is not None:
                equity_before = cash + sum(
                    shares[sym] * (last_prices[sym] or 0.0) for sym in instruments
                )
                traded_notional = 0.0
                for sym in instruments:
                    price = row[sym].price
                    if price is None:
                        continue
                    target_w = pending_targets.get(sym)
                    if target_w is None:
                        continue
                    target_shares = (
                        (target_w * equity_before) / price if equity_before > 0 else 0.0
                    )
                    delta = target_shares - shares[sym]
                    if abs(delta) > 1e-12:
                        notional = delta * price
                        traded_notional += abs(notional)
                        cash -= notional
                        prev_shares = shares[sym]
                        shares[sym] = target_shares
                        if abs(target_shares) <= 1e-12:
                            shares[sym] = 0.0
                            entry_price[sym] = None
                            holding_sessions[sym] = 0
                        elif prev_shares == 0.0 or (prev_shares * target_shares < 0):
                            entry_price[sym] = price
                            holding_sessions[sym] = 1
                cost = traded_notional * (self.fee_rate + self.slippage_rate)
                cash -= cost
                turnover = traded_notional / equity_before if equity_before > 0 else 0.0

            asset_values = {
                sym: shares[sym] * (last_prices[sym] or 0.0) for sym in instruments
            }
            total_value = cash + sum(asset_values.values())
            actual_weights = {
                sym: asset_values[sym] / total_value if total_value > 0 else 0.0
                for sym in instruments
            }
            gross_exposure = sum(abs(w) for w in actual_weights.values())

            planned_orders, display_targets = self._plan_next_targets(
                instruments=instruments,
                row=row,
                shares=shares,
                actual_weights=actual_weights,
                entry_price=entry_price,
                holding_sessions=holding_sessions,
            )
            for sym in instruments:
                if (
                    abs(shares[sym]) > 1e-12
                    and pending_targets is not None
                    and holding_sessions[sym] >= 1
                ):
                    holding_sessions[sym] += 1

            target_gross = sum(abs(w) for w in display_targets.values())
            target_net = sum(display_targets.values())
            realized_ret = (total_value / previous_total - 1.0) if idx > 0 else None
            target_end = schedule[min(idx + 1, len(schedule) - 1)]
            results.append(
                PortfolioResult(
                    result_id=f"{self.strategy_id}:{self.portfolio_id}:{session.isoformat()}",
                    portfolio_id=self.portfolio_id,
                    strategy_id=self.strategy_id,
                    decision_time=session,
                    target_end=target_end,
                    target_weights=display_targets,
                    actual_weights=actual_weights,
                    gross_exposure=target_gross,
                    net_exposure=target_net,
                    max_gross_exposure=self.policy.max_gross_exposure,
                    turnover=turnover,
                    transaction_cost=cost,
                    cash_value=cash,
                    total_value=total_value,
                    realized_return=realized_ret,
                    currency=self.currency or market_data.currency,
                    diagnostics={
                        "execution_assumption": "close_confirmed_next_tradable_session",
                        "actual_gross_exposure": gross_exposure,
                    },
                )
            )
            pending_targets = planned_orders
            previous_total = total_value

        return PortfolioResultBatch(tuple(results))

    def _plan_next_targets(
        self,
        *,
        instruments: tuple[str, ...],
        row: Mapping[str, object],
        shares: Mapping[str, float],
        actual_weights: Mapping[str, float],
        entry_price: Mapping[str, float | None],
        holding_sessions: Mapping[str, int],
    ) -> tuple[dict[str, float | None], dict[str, float]]:
        display_targets: dict[str, float] = {}
        planned_orders: dict[str, float | None] = {}
        candidates: list[tuple[float, str, int]] = []
        thresholds = self.policy.per_instrument_thresholds or {}
        tp_map = self.policy.take_profit_pct or {}

        for sym in instruments:
            cell = row[sym]
            price = getattr(cell, "price", None)
            pred = getattr(cell, "prediction", None)
            sel = getattr(cell, "selection", None)
            signal_dir = 0
            score = 0.0
            if (
                pred is not None
                and sel is not None
                and sel.status is SelectionStatus.ACCEPTED
                and pred.prediction_value is not None
            ):
                if pred.prediction_type in ("binary_direction", "direction"):
                    signal_dir = (
                        1
                        if pred.prediction_value == 1
                        else -1
                        if pred.prediction_value == -1
                        else 0
                    )
                elif pred.prediction_type == "expected_return":
                    val = float(pred.prediction_value)
                    signal_dir = 1 if val > 0 else -1 if val < 0 else 0
                score = (
                    float(pred.reliability.value)
                    if pred.reliability is not None
                    and pred.reliability.value is not None
                    else 1.0
                )
                min_thresh = thresholds.get(sym)
                if min_thresh is not None and score < min_thresh:
                    signal_dir = 0

            held = shares[sym]
            if abs(held) > 1e-12:
                held_sign = 1 if held > 0 else -1
                should_exit = False
                if (
                    self.policy.max_holding_sessions is not None
                    and holding_sessions[sym] >= self.policy.max_holding_sessions
                ):
                    should_exit = True
                if (
                    not should_exit
                    and sym in tp_map
                    and price is not None
                    and entry_price[sym] is not None
                ):
                    unrealized = (price / float(entry_price[sym]) - 1.0) * held_sign
                    if unrealized >= tp_map[sym]:
                        should_exit = True
                if (
                    not should_exit
                    and self.policy.exit_on_reversal
                    and signal_dir != 0
                    and signal_dir != held_sign
                ):
                    should_exit = True
                    if self.policy.reverse_immediately and (
                        signal_dir > 0 or self.policy.allow_short
                    ):
                        candidates.append((score, sym, signal_dir))
                        display_targets[sym] = 0.0
                        planned_orders[sym] = 0.0
                        continue

                if should_exit:
                    display_targets[sym] = 0.0
                    planned_orders[sym] = 0.0
                else:
                    display_targets[sym] = actual_weights[sym]
                    planned_orders[sym] = None
            else:
                display_targets[sym] = 0.0
                planned_orders[sym] = None
                if signal_dir > 0 or (signal_dir < 0 and self.policy.allow_short):
                    candidates.append((score, sym, signal_dir))

        used_gross = sum(abs(w) for w in display_targets.values())
        if used_gross > self.policy.max_gross_exposure:
            scale = self.policy.max_gross_exposure / used_gross
            display_targets = {sym: w * scale for sym, w in display_targets.items()}
            used_gross = self.policy.max_gross_exposure
        remaining = max(0.0, self.policy.max_gross_exposure - used_gross)
        candidates.sort(key=lambda item: (-item[0], item[1]))
        for _, sym, direction in candidates:
            if remaining <= 1e-12:
                break
            alloc = min(self.policy.max_single_asset_weight, remaining)
            display_targets[sym] = direction * alloc
            planned_orders[sym] = direction * alloc
            remaining -= alloc

        return planned_orders, display_targets
