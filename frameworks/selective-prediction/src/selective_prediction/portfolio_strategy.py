"""Daily multi-asset allocation, next-Open execution and portfolio accounting."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime

from .contracts import (
    ContractValidationError,
    MarketObservation,
    PortfolioMarketData,
    PortfolioMarketMember,
    PortfolioPositionResult,
    PortfolioStrategyResult,
    PortfolioStrategyResultBatch,
    PortfolioTradeResult,
    Prediction,
    PredictionBatch,
    SelectionStatus,
    _validate_signal_availability,
)
from .interfaces import Strategy


def _finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise ContractValidationError(f"{name} must be finite")
    if not math.isfinite(value):
        raise ContractValidationError(f"{name} must be finite")
    return float(value)


def _instant(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ContractValidationError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class PortfolioSignalRule:
    """Bind one instrument to one method's native direction and score scale."""

    instrument: str
    method_id: str
    variant_id: str
    reliability_name: str
    reliability_unit: str
    min_reliability: float
    up_weight: float
    down_weight: float = 0.0
    max_holding_sessions: int | None = None
    take_profit_return: float | None = None

    def __post_init__(self) -> None:
        for name in (
            "instrument",
            "method_id",
            "variant_id",
            "reliability_name",
            "reliability_unit",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ContractValidationError(f"{name} must be a non-empty string")
        for name in ("min_reliability", "up_weight", "down_weight"):
            _finite(getattr(self, name), name)
        if self.up_weight < 0 or self.down_weight > 0:
            raise ContractValidationError(
                "Up weights must be nonnegative and Down weights nonpositive"
            )
        if self.max_holding_sessions is not None and (
            isinstance(self.max_holding_sessions, bool)
            or not isinstance(self.max_holding_sessions, int)
            or self.max_holding_sessions < 1
        ):
            raise ContractValidationError("max_holding_sessions must be positive")
        if self.take_profit_return is not None:
            _finite(self.take_profit_return, "take_profit_return")
            if self.take_profit_return <= 0:
                raise ContractValidationError("take_profit_return must be positive")


@dataclass(frozen=True, slots=True)
class _PendingOrder:
    session_date: date
    decision_time: datetime
    target_weight: float
    prediction: Prediction | None = None


@dataclass(slots=True)
class _PositionState:
    quantity: float = 0.0
    entry_price: float | None = None
    holding_sessions: int = 0
    entry_prediction: Prediction | None = None


class PortfolioStrategy(Strategy):
    """Run a daily portfolio without same-close fills or implicit FX conversion."""

    def __init__(
        self,
        *,
        strategy_id: str,
        initial_capital: float,
        initial_weights: Mapping[str, float] | None = None,
        signal_rules: Mapping[str, PortfolioSignalRule] | None = None,
        max_gross_exposure: float = 1.0,
        max_instrument_exposure: float = 1.0,
        commission_bps: float = 0.0,
        slippage_bps: float = 0.0,
        short_borrow_bps_per_session: float = 0.0,
        short_distribution_bps_per_session: float = 0.0,
        cash_return_bps_per_session: float = 0.0,
    ) -> None:
        if not isinstance(strategy_id, str) or not strategy_id.strip():
            raise ContractValidationError("strategy_id must be a non-empty string")
        self.initial_capital = _finite(initial_capital, "initial_capital")
        self.max_gross_exposure = _finite(max_gross_exposure, "max_gross_exposure")
        self.max_instrument_exposure = _finite(
            max_instrument_exposure, "max_instrument_exposure"
        )
        if self.initial_capital <= 0:
            raise ContractValidationError("initial_capital must be positive")
        if not 0 < self.max_gross_exposure <= 1:
            raise ContractValidationError("max_gross_exposure must be in (0, 1]")
        if not 0 < self.max_instrument_exposure <= 1:
            raise ContractValidationError("max_instrument_exposure must be in (0, 1]")
        cost_names = (
            "commission_bps",
            "slippage_bps",
            "short_borrow_bps_per_session",
            "short_distribution_bps_per_session",
        )
        for name in cost_names:
            value = _finite(locals()[name], name)
            if value < 0:
                raise ContractValidationError(f"{name} must be nonnegative")
            if name in ("commission_bps", "slippage_bps") and value >= 10000:
                raise ContractValidationError(f"{name} must be below 10000")
            setattr(self, name, value)
        self.cash_return_bps_per_session = _finite(
            cash_return_bps_per_session, "cash_return_bps_per_session"
        )
        if self.cash_return_bps_per_session <= -10000:
            raise ContractValidationError(
                "cash_return_bps_per_session must be above -10000"
            )
        if initial_weights is not None and signal_rules is not None:
            raise ContractValidationError(
                "initial_weights and signal_rules select different strategy modes"
            )
        self.strategy_id = strategy_id
        self._equal_weight = initial_weights is None and signal_rules is None
        if initial_weights is None:
            self.initial_weights = None
        else:
            if not isinstance(initial_weights, Mapping) or not initial_weights:
                raise ContractValidationError("initial_weights must be a nonempty map")
            self.initial_weights = {
                instrument: _finite(weight, f"initial_weights[{instrument}]")
                for instrument, weight in initial_weights.items()
            }
            if any(weight < 0 for weight in self.initial_weights.values()):
                raise ContractValidationError(
                    "Buy and Hold initial weights must be nonnegative"
                )
        if signal_rules is None:
            self.signal_rules: dict[str, PortfolioSignalRule] = {}
        else:
            if not isinstance(signal_rules, Mapping) or not signal_rules:
                raise ContractValidationError("signal_rules must be a nonempty map")
            self.signal_rules = dict(signal_rules)
            for instrument, rule in self.signal_rules.items():
                if not isinstance(rule, PortfolioSignalRule):
                    raise ContractValidationError(
                        "signal_rules values must be PortfolioSignalRule records"
                    )
                if instrument != rule.instrument:
                    raise ContractValidationError(
                        "signal rule key must match its instrument"
                    )
        self.commission_bps = self.commission_bps
        self.slippage_bps = self.slippage_bps

    def _scale_weights(self, requested: Mapping[str, float]) -> dict[str, float]:
        bounded = {
            instrument: math.copysign(
                min(abs(weight), self.max_instrument_exposure), weight
            )
            for instrument, weight in requested.items()
        }
        gross = math.fsum(abs(weight) for weight in bounded.values())
        if gross > self.max_gross_exposure:
            scale = self.max_gross_exposure / gross
            bounded = {
                instrument: weight * scale for instrument, weight in bounded.items()
            }
        return bounded

    @staticmethod
    def _sessions(member: PortfolioMarketMember) -> list[tuple[date, datetime]]:
        observation_by_close = {
            _instant(observation.observed_at, "observed_at"): observation
            for observation in member.market_data.observations
            if isinstance(observation.observed_at, datetime)
        }
        return [
            (observation_by_close[close].session_date, close)
            for close in member.expected_session_closes
        ]

    @staticmethod
    def _open_observations(
        member: PortfolioMarketMember,
    ) -> dict[date, MarketObservation]:
        if member.execution_market_data is None:
            return {}
        return {
            observation.session_date: observation
            for observation in member.execution_market_data.observations
        }

    def _validate_inputs(
        self,
        portfolio: PortfolioMarketData,
        predictions: PredictionBatch | None,
    ) -> tuple[
        dict[str, PortfolioMarketMember], dict[tuple[str, datetime], Prediction]
    ]:
        instruments = [member.market_data.instrument for member in portfolio.members]
        if any(
            member.market_data.price_field != "Close" for member in portfolio.members
        ):
            raise ContractValidationError(
                'portfolio strategy market_data must use price_field="Close"'
            )
        if any(not member.expected_session_closes for member in portfolio.members):
            raise ContractValidationError(
                "portfolio strategy requires an expected close schedule per member"
            )
        if self.initial_weights is not None and set(self.initial_weights) - set(
            instruments
        ):
            raise ContractValidationError(
                "initial_weights contain an instrument outside the portfolio"
            )
        if set(self.signal_rules) - set(instruments):
            raise ContractValidationError(
                "signal_rules contain an instrument outside the portfolio"
            )
        if predictions is None or not self.signal_rules:
            return (
                {member.market_data.instrument: member for member in portfolio.members},
                {},
            )
        if predictions.schema_version != 2:
            raise ContractValidationError(
                "portfolio signal strategies require PredictionBatch schema_version=2"
            )
        _validate_signal_availability(predictions)
        portfolio.validate_predictions(predictions)
        member_by_id = {
            member.market_data.instrument: member for member in portfolio.members
        }
        sessions = {
            instrument: self._sessions(member)
            for instrument, member in member_by_id.items()
        }
        selections = {item.prediction_id: item for item in predictions.selections}
        events: dict[tuple[str, datetime], Prediction] = {}
        for prediction in predictions.predictions:
            instrument = prediction.instrument
            if not isinstance(prediction.decision_time, datetime):
                raise ContractValidationError(
                    "portfolio prediction decision_time must be a timestamp"
                )
            decision = _instant(prediction.decision_time, "decision_time")
            member_sessions = sessions[instrument]
            close_index = next(
                (
                    index
                    for index, (_, close) in enumerate(member_sessions)
                    if close == decision
                ),
                None,
            )
            if close_index is None:
                raise ContractValidationError(
                    "portfolio prediction decision_time must match an expected close"
                )
            if prediction.instrument not in self.signal_rules:
                continue
            rule = self.signal_rules[instrument]
            if (
                prediction.method_id != rule.method_id
                or prediction.variant_id != rule.variant_id
            ):
                continue
            if (
                prediction.prediction_type != "binary_direction"
                or isinstance(prediction.prediction_value, bool)
                or prediction.prediction_value not in (0, 1)
                or prediction.reliability is None
                or prediction.reliability.name != rule.reliability_name
                or prediction.reliability.unit != rule.reliability_unit
            ):
                raise ContractValidationError(
                    "portfolio prediction does not match its configured signal rule"
                )
            if (
                prediction.model_revision is None
                or prediction.threshold_revision is None
            ):
                raise ContractValidationError(
                    "portfolio signals require model_revision and threshold_revision"
                )
            if close_index + 1 >= len(member_sessions):
                raise ContractValidationError(
                    "portfolio signal has no next scheduled session"
                )
            next_session = member_sessions[close_index + 1][0]
            if (
                type(prediction.target_start) is not date
                or prediction.target_start != next_session
            ):
                raise ContractValidationError(
                    "portfolio prediction target_start must match the next session"
                )
            if prediction.target_end is not None and (
                type(prediction.target_end) is not date
                or prediction.target_end <= prediction.target_start
            ):
                raise ContractValidationError(
                    "portfolio prediction target_end must follow target_start"
                )
            key = (instrument, decision)
            if key in events:
                raise ContractValidationError(
                    "only one configured portfolio signal is allowed per instrument and close"
                )
            if selections[prediction.prediction_id].status is SelectionStatus.ACCEPTED:
                events[key] = prediction
        return member_by_id, events

    def _open_is_executable(
        self,
        order: _PendingOrder,
        observation: MarketObservation,
        session_close: datetime,
    ) -> tuple[datetime, datetime, datetime] | None:
        timestamps = (
            observation.observed_at,
            observation.available_at,
            observation.tradable_at,
        )
        if any(
            not isinstance(value, datetime)
            or value.tzinfo is None
            or value.utcoffset() != UTC.utcoffset(value)
            for value in timestamps
        ):
            return None
        observed, available, tradable = (
            _instant(value, "Open timestamp") for value in timestamps
        )
        if (
            available > observed
            or tradable > observed
            or observed <= order.decision_time
            or observed >= session_close
        ):
            return None
        return observed, available, tradable

    def _apply_open_group(
        self,
        portfolio: PortfolioMarketData,
        event_time: datetime,
        orders: list[tuple[str, _PendingOrder, MarketObservation]],
        states: dict[str, _PositionState],
        cash: float,
        marks: Mapping[str, float],
    ) -> tuple[float, list[PortfolioTradeResult], float, float]:
        nav_before = cash + math.fsum(
            states[instrument].quantity * price for instrument, price in marks.items()
        )
        if nav_before <= 0 or not math.isfinite(nav_before):
            raise ContractValidationError("portfolio NAV must remain positive")
        references = {
            instrument: observation.price for instrument, _, observation in orders
        }
        desired: dict[str, float] = {}
        for instrument, order, _ in orders:
            current = states[instrument].quantity
            target = order.target_weight
            if (
                current
                and target
                and math.copysign(1, current) != math.copysign(1, target)
            ):
                target = 0.0
            desired[instrument] = target

        commission_rate = self.commission_bps / 10000
        slippage_rate = self.slippage_bps / 10000

        def candidate(scale: float):
            new_quantities = {
                instrument: state.quantity for instrument, state in states.items()
            }
            deltas: dict[str, float] = {}
            for instrument, target in desired.items():
                reference = references[instrument]
                target_notional = target * scale * nav_before
                target_quantity = target_notional / reference
                delta = target_quantity - states[instrument].quantity
                if abs(delta) > 1e-12:
                    deltas[instrument] = delta
                    new_quantities[instrument] = target_quantity
            commissions = {
                instrument: abs(delta * references[instrument]) * commission_rate
                for instrument, delta in deltas.items()
            }
            slippages = {
                instrument: abs(delta * references[instrument]) * slippage_rate
                for instrument, delta in deltas.items()
            }
            new_cash = cash - math.fsum(
                delta * references[instrument]
                + commissions[instrument]
                + slippages[instrument]
                for instrument, delta in deltas.items()
            )
            collateral = math.fsum(
                max(0.0, -new_quantities[instrument] * marks[instrument])
                for instrument in new_quantities
            )
            nav = new_cash + math.fsum(
                new_quantities[instrument] * marks[instrument]
                for instrument in new_quantities
            )
            gross = (
                math.fsum(
                    abs(new_quantities[instrument] * marks[instrument])
                    for instrument in new_quantities
                )
                / nav
                if nav > 0
                else math.inf
            )
            per_instrument = (
                max(
                    (
                        abs(new_quantities[instrument] * marks[instrument]) / nav
                        for instrument in new_quantities
                    ),
                    default=0.0,
                )
                if nav > 0
                else math.inf
            )
            feasible = (
                nav > 0
                and new_cash - collateral >= -1e-8
                and gross <= self.max_gross_exposure + 1e-8
                and per_instrument <= self.max_instrument_exposure + 1e-8
            )
            return feasible, new_quantities, new_cash, deltas, commissions, slippages

        feasible, quantities, new_cash, deltas, commissions, slippages = candidate(1.0)
        if not feasible:
            lower, upper = 0.0, 1.0
            safe = candidate(0.0)
            if not safe[0]:
                raise ContractValidationError(
                    "portfolio limits cannot be restored without an additional Open"
                )
            for _ in range(60):
                midpoint = (lower + upper) / 2
                trial = candidate(midpoint)
                if trial[0]:
                    lower = midpoint
                    safe = trial
                else:
                    upper = midpoint
            _, quantities, new_cash, deltas, commissions, slippages = safe

        trades: list[PortfolioTradeResult] = []
        turnover_amount = 0.0
        fees = 0.0
        order_by_instrument = {instrument: order for instrument, order, _ in orders}
        observation_by_instrument = {
            instrument: observation for instrument, _, observation in orders
        }
        for instrument, delta in deltas.items():
            state = states[instrument]
            prior = state.quantity
            resulting = quantities[instrument]
            order = order_by_instrument[instrument]
            observation = observation_by_instrument[instrument]
            reference = observation.price
            execution = (
                reference * (1 + slippage_rate)
                if delta > 0
                else reference * (1 - slippage_rate)
            )
            if abs(prior) <= 1e-12:
                action = "open_long" if resulting > 0 else "open_short"
            elif abs(resulting) <= 1e-12:
                action = "close_long" if prior > 0 else "close_short"
            elif prior > 0:
                action = "increase_long" if resulting > prior else "reduce_long"
            else:
                action = "increase_short" if resulting < prior else "reduce_short"
            prediction = order.prediction
            trade = PortfolioTradeResult(
                trade_id=(
                    f"{self.strategy_id}:{instrument}:{event_time.isoformat()}:{action}"
                ),
                instrument=instrument,
                action=action,
                executed_at=event_time,
                quantity=delta,
                reference_price=reference,
                execution_price=execution,
                commission_amount=commissions[instrument],
                slippage_amount=slippages[instrument],
                prediction_id=prediction.prediction_id if prediction else None,
                method_id=prediction.method_id if prediction else None,
                variant_id=prediction.variant_id if prediction else None,
                model_revision=prediction.model_revision if prediction else None,
                threshold_revision=prediction.threshold_revision
                if prediction
                else None,
                signal_available_at=(
                    prediction.signal_available_at if prediction else None
                ),
            )
            trades.append(trade)
            turnover_amount += abs(delta * reference)
            fees += trade.commission_amount + trade.slippage_amount
            if abs(prior) <= 1e-12 and abs(resulting) > 1e-12:
                state.entry_price = execution
                state.holding_sessions = 0
                state.entry_prediction = prediction
            elif abs(resulting) <= 1e-12:
                state.entry_price = None
                state.holding_sessions = 0
                state.entry_prediction = None
            elif prior * resulting > 0 and abs(resulting) > abs(prior):
                old_price = state.entry_price or execution
                state.entry_price = (
                    abs(prior) * old_price + abs(delta) * execution
                ) / abs(resulting)
                if state.entry_prediction is None:
                    state.entry_prediction = prediction
            state.quantity = resulting
        return new_cash, trades, turnover_amount, fees

    def run(
        self,
        market_data: PortfolioMarketData,
        predictions: PredictionBatch | None = None,
    ) -> PortfolioStrategyResultBatch:
        if not isinstance(market_data, PortfolioMarketData):
            raise ContractValidationError("market_data must be PortfolioMarketData")
        members, signal_events = self._validate_inputs(market_data, predictions)
        schedules = {
            instrument: self._sessions(member) for instrument, member in members.items()
        }
        opens = {
            instrument: self._open_observations(member)
            for instrument, member in members.items()
        }
        timeline = sorted(
            {
                close
                for member in members.values()
                for close in member.expected_session_closes
            }
        )
        if not timeline:
            raise ContractValidationError("portfolio has no expected session closes")
        close_events = {
            close: [
                instrument
                for instrument, member in members.items()
                if close in member.expected_session_closes
            ]
            for close in timeline
        }
        open_events: list[tuple[datetime, str, date, datetime, MarketObservation]] = []
        for instrument, session_list in schedules.items():
            member_opens = opens[instrument]
            for session_date, close in session_list:
                observation = member_opens.get(session_date)
                if observation is None or not isinstance(
                    observation.observed_at, datetime
                ):
                    continue
                open_events.append(
                    (
                        _instant(observation.observed_at, "Open observed_at"),
                        instrument,
                        session_date,
                        close,
                        observation,
                    )
                )
        open_events.sort(key=lambda item: (item[0], item[1]))
        processed_opens: set[tuple[str, date]] = set()
        states = {instrument: _PositionState() for instrument in members}
        requested_weights = {instrument: 0.0 for instrument in members}
        target_weights = dict(requested_weights)
        if self.signal_rules:
            pass
        elif self.initial_weights is None:
            equal = 1.0 / len(members)
            requested_weights = {instrument: equal for instrument in members}
            target_weights = self._scale_weights(requested_weights)
        else:
            requested_weights = {
                instrument: self.initial_weights.get(instrument, 0.0)
                for instrument in members
            }
            target_weights = self._scale_weights(requested_weights)
        pending: dict[str, _PendingOrder] = {}
        cash = self.initial_capital
        initial_orders_queued = False
        previous_nav: float | None = None
        current_turnover_amount = 0.0
        current_fees = 0.0
        current_financing = 0.0
        current_cash_return = 0.0
        trade_for_output: dict[str, PortfolioTradeResult] = {}
        all_open_events = iter(open_events)
        next_open = next(all_open_events, None)
        results: list[PortfolioStrategyResult] = []
        cost_rate_settings = {
            "commission_bps": self.commission_bps,
            "slippage_bps": self.slippage_bps,
            "short_borrow_bps_per_session": self.short_borrow_bps_per_session,
            "short_distribution_bps_per_session": self.short_distribution_bps_per_session,
            "cash_return_bps_per_session": self.cash_return_bps_per_session,
        }

        for decision_time in timeline:
            due_events: list[
                tuple[datetime, str, date, datetime, MarketObservation]
            ] = []
            while next_open is not None and next_open[0] <= decision_time:
                if (next_open[1], next_open[2]) not in processed_opens:
                    due_events.append(next_open)
                next_open = next(all_open_events, None)
            grouped: dict[datetime, list] = {}
            for event in due_events:
                grouped.setdefault(event[0], []).append(event)
            for event_time, event_group in grouped.items():
                candidates: list[tuple[str, _PendingOrder, MarketObservation]] = []
                for (
                    _,
                    instrument,
                    session_date,
                    session_close,
                    observation,
                ) in event_group:
                    key = (instrument, session_date)
                    processed_opens.add(key)
                    order = pending.get(instrument)
                    if order is None or order.session_date != session_date:
                        continue
                    executable = self._open_is_executable(
                        order, observation, session_close
                    )
                    if executable is not None:
                        candidates.append((instrument, order, observation))
                    pending.pop(instrument, None)
                if not candidates:
                    continue
                marks = {}
                open_by_instrument = {
                    instrument: observation for instrument, _, observation in candidates
                }
                for instrument in members:
                    if instrument in open_by_instrument:
                        marks[instrument] = open_by_instrument[instrument].price
                    else:
                        marks[instrument] = market_data.align_price(
                            instrument, event_time
                        ).price
                cash, trades, turnover, fees = self._apply_open_group(
                    market_data,
                    event_time,
                    candidates,
                    states,
                    cash,
                    marks,
                )
                current_turnover_amount += turnover
                current_fees += fees
                trade_for_output.update({trade.instrument: trade for trade in trades})

            closed_instruments = close_events[decision_time]
            close_marks = {
                instrument: market_data.align_price(instrument, decision_time)
                for instrument in members
            }
            for instrument in closed_instruments:
                session_date = next(
                    date_value
                    for date_value, close in schedules[instrument]
                    if close == decision_time
                )
                if (
                    pending.get(instrument)
                    and pending[instrument].session_date == session_date
                ):
                    pending.pop(instrument, None)
                state = states[instrument]
                if abs(state.quantity) > 1e-12:
                    state.holding_sessions += 1
                    mark_price = close_marks[instrument].price
                    if state.quantity < 0:
                        financing = (
                            abs(state.quantity * mark_price)
                            * (
                                self.short_borrow_bps_per_session
                                + self.short_distribution_bps_per_session
                            )
                            / 10000
                        )
                        cash -= financing
                        current_financing += financing

            if self._equal_weight and not initial_orders_queued:
                for instrument, session_list in schedules.items():
                    last_close_index = max(
                        (
                            index
                            for index, (_, close) in enumerate(session_list)
                            if close <= decision_time
                        ),
                        default=-1,
                    )
                    target_index = last_close_index + 1
                    if target_index < len(session_list):
                        session_date = session_list[target_index][0]
                        pending[instrument] = _PendingOrder(
                            session_date,
                            decision_time,
                            target_weights[instrument],
                        )
                initial_orders_queued = True
            elif self.initial_weights is not None and not initial_orders_queued:
                for instrument, session_list in schedules.items():
                    last_close_index = max(
                        (
                            index
                            for index, (_, close) in enumerate(session_list)
                            if close <= decision_time
                        ),
                        default=-1,
                    )
                    target_index = last_close_index + 1
                    if target_index < len(session_list):
                        pending[instrument] = _PendingOrder(
                            session_list[target_index][0],
                            decision_time,
                            target_weights[instrument],
                        )
                initial_orders_queued = True

            changed_targets: dict[str, Prediction | None] = {}
            if self.signal_rules:
                for instrument in closed_instruments:
                    state = states[instrument]
                    rule = self.signal_rules.get(instrument)
                    trigger_exit = False
                    if rule is not None and abs(state.quantity) > 1e-12:
                        close_price = close_marks[instrument].price
                        if (
                            rule.max_holding_sessions is not None
                            and state.holding_sessions >= rule.max_holding_sessions
                        ):
                            trigger_exit = True
                        if (
                            rule.take_profit_return is not None
                            and state.entry_price is not None
                            and math.copysign(1, state.quantity)
                            * (close_price / state.entry_price - 1)
                            >= rule.take_profit_return
                        ):
                            trigger_exit = True
                    prediction = signal_events.get((instrument, decision_time))
                    if trigger_exit:
                        requested_weights[instrument] = 0.0
                        changed_targets[instrument] = None
                        continue
                    if prediction is None:
                        continue
                    rule = self.signal_rules[instrument]
                    reliability = prediction.reliability
                    if reliability is None or reliability.value is None:
                        continue
                    if reliability.value < rule.min_reliability:
                        continue
                    direction_weight = (
                        rule.up_weight
                        if prediction.prediction_value == 1
                        else rule.down_weight
                    )
                    if (
                        state.quantity
                        and direction_weight
                        and (
                            math.copysign(1, direction_weight)
                            != math.copysign(1, state.quantity)
                        )
                    ):
                        direction_weight = 0.0
                    requested_weights[instrument] = direction_weight
                    changed_targets[instrument] = prediction
                if changed_targets:
                    new_targets = self._scale_weights(requested_weights)
                    for instrument, weight in new_targets.items():
                        if not math.isclose(
                            weight,
                            target_weights.get(instrument, 0.0),
                            rel_tol=0.0,
                            abs_tol=1e-12,
                        ):
                            schedule = schedules[instrument]
                            index = next(
                                (
                                    position
                                    for position, (_, close) in enumerate(schedule)
                                    if close == decision_time
                                ),
                                None,
                            )
                            if index is None or index + 1 >= len(schedule):
                                continue
                            pending[instrument] = _PendingOrder(
                                schedule[index + 1][0],
                                decision_time,
                                weight,
                                changed_targets.get(instrument),
                            )
                    target_weights = new_targets

            free_before_cash_return = cash - math.fsum(
                max(0.0, -states[instrument].quantity * close_marks[instrument].price)
                for instrument in members
            )
            if free_before_cash_return < -1e-8:
                raise ContractValidationError(
                    "portfolio free cash fell below short collateral"
                )
            current_cash_return = (
                max(0.0, free_before_cash_return)
                * self.cash_return_bps_per_session
                / 10000
            )
            cash += current_cash_return

            nav = cash + math.fsum(
                states[instrument].quantity * close_marks[instrument].price
                for instrument in members
            )
            if nav <= 0 or not math.isfinite(nav):
                raise ContractValidationError("portfolio NAV must remain positive")
            collateral = math.fsum(
                max(0.0, -states[instrument].quantity * close_marks[instrument].price)
                for instrument in members
            )
            free_cash = cash - collateral
            if free_cash < -1e-8:
                raise ContractValidationError(
                    "portfolio free cash fell below short collateral"
                )
            positions = tuple(
                PortfolioPositionResult(
                    position_id=f"{self.strategy_id}:{instrument}",
                    instrument=instrument,
                    target_weight=target_weights.get(instrument, 0.0),
                    actual_weight=(
                        states[instrument].quantity
                        * close_marks[instrument].price
                        / nav
                    ),
                    quantity=states[instrument].quantity,
                    mark_price=close_marks[instrument].price,
                    price_observed_at=(
                        close_marks[instrument].observed_at
                        if isinstance(close_marks[instrument].observed_at, datetime)
                        else None
                    ),
                    price_available_at=(
                        close_marks[instrument].available_at
                        if isinstance(close_marks[instrument].available_at, datetime)
                        else None
                    ),
                    executed_trade=trade_for_output.get(instrument),
                )
                for instrument in members
            )
            gross = math.fsum(abs(position.actual_weight) for position in positions)
            net = math.fsum(position.actual_weight for position in positions)
            if gross > self.max_gross_exposure + 1e-8:
                raise ContractValidationError(
                    "marked portfolio exceeds max_gross_exposure"
                )
            if max((abs(item.actual_weight) for item in positions), default=0) > (
                self.max_instrument_exposure + 1e-8
            ):
                raise ContractValidationError(
                    "marked portfolio exceeds max_instrument_exposure"
                )
            turnover = current_turnover_amount / previous_nav if previous_nav else 0.0
            result = PortfolioStrategyResult(
                result_id=f"{self.strategy_id}:{market_data.portfolio_id}:{decision_time.isoformat()}",
                decision_time=decision_time,
                nav=nav,
                free_cash=max(0.0, free_cash),
                restricted_short_collateral=collateral,
                gross_exposure=gross,
                net_exposure=net,
                positions=positions,
                turnover=turnover,
                transaction_cost=current_fees,
                financing_cost=current_financing,
                cash_return=current_cash_return,
            )
            results.append(result)
            previous_nav = nav
            current_turnover_amount = 0.0
            current_fees = 0.0
            current_financing = 0.0
            current_cash_return = 0.0
            trade_for_output = {}

        assumptions = {
            "initial_capital": self.initial_capital,
            "max_gross_exposure": self.max_gross_exposure,
            "max_instrument_exposure": self.max_instrument_exposure,
            **cost_rate_settings,
            "members": [
                {
                    "instrument": instrument,
                    "dataset_id": member.market_data.dataset_id,
                    "snapshot_id": member.market_data.snapshot_id,
                    "input_sha256": member.market_data.input_sha256,
                    "execution_dataset_id": (
                        member.execution_market_data.dataset_id
                        if member.execution_market_data
                        else None
                    ),
                    "execution_snapshot_id": (
                        member.execution_market_data.snapshot_id
                        if member.execution_market_data
                        else None
                    ),
                    "execution_input_sha256": (
                        member.execution_market_data.input_sha256
                        if member.execution_market_data
                        else None
                    ),
                    "calendar_id": member.calendar_id,
                    "calendar_version": member.calendar_version,
                }
                for instrument, member in members.items()
            ],
        }
        result_batch = PortfolioStrategyResultBatch(
            portfolio_id=market_data.portfolio_id,
            strategy_id=self.strategy_id,
            currency=market_data.price_unit,
            results=tuple(results),
            max_gross_exposure=self.max_gross_exposure,
            assumptions=assumptions,
        )
        market_data.validate_result_batch(result_batch)
        return result_batch


__all__ = ["PortfolioSignalRule", "PortfolioStrategy"]
