"""Reusable method-strategy composition and signal compatibility contracts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from .contracts import (
    ContractValidationError,
    MarketData,
    Prediction,
    PredictionBatch,
    Selection,
    SelectionStatus,
    StrategyResult,
    StrategyResultBatch,
)
from .interfaces import PredictionRequest, SelectivePredictionMethod, Strategy


def _as_date(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


@dataclass(frozen=True, slots=True)
class SignalCompatibility:
    """Strategy-side preconditions for consuming a PredictionBatch."""

    supported_prediction_types: tuple[str, ...] = (
        "binary_direction",
        "direction",
        "expected_return",
    )
    require_target_end: bool = True
    allow_missing_signals: bool = True
    non_accepted_exposure: float = 0.0


def validate_signal_compatibility(
    market_data: MarketData,
    predictions: PredictionBatch,
    compatibility: SignalCompatibility | None = None,
) -> dict[date, tuple[Prediction, Selection]]:
    """Validate signal compatibility, time ordering, and known availability."""
    rules = compatibility or SignalCompatibility()
    selections = {item.prediction_id: item for item in predictions.selections}
    observations_by_date = {obs.session_date: obs for obs in market_data.observations}
    by_decision: dict[date, tuple[Prediction, Selection]] = {}

    for prediction in predictions.predictions:
        if prediction.instrument != market_data.instrument:
            raise ContractValidationError(
                f"signal instrument {prediction.instrument!r} does not match {market_data.instrument!r}"
            )
        if prediction.prediction_type not in rules.supported_prediction_types:
            raise ContractValidationError(
                f"unsupported prediction_type {prediction.prediction_type!r}"
            )
        if rules.require_target_end and prediction.target_end is None:
            raise ContractValidationError("signal target_end is required")
        decision_day = _as_date(prediction.decision_time)
        cutoff_day = _as_date(prediction.information_cutoff)
        if cutoff_day > decision_day:
            raise ContractValidationError(
                "information_cutoff cannot follow decision_time"
            )
        obs = observations_by_date.get(decision_day)
        if obs is not None and obs.available_at is not None:
            available_day = _as_date(obs.available_at)
            if available_day > decision_day:
                raise ContractValidationError(
                    f"observation available_at {obs.available_at} follows decision_time {prediction.decision_time}"
                )
        if decision_day in by_decision:
            raise ContractValidationError(
                f"duplicate signal for decision_time {decision_day.isoformat()}"
            )
        by_decision[decision_day] = (prediction, selections[prediction.prediction_id])
    return by_decision


def compose_strategy(
    market_data: MarketData,
    strategy: Strategy,
    *,
    method: SelectivePredictionMethod | None = None,
    request: PredictionRequest | None = None,
    predictions: PredictionBatch | None = None,
    compatibility: SignalCompatibility | None = None,
) -> StrategyResultBatch:
    """Compose an optional SelectivePredictionMethod with a Strategy."""
    if method is not None and predictions is not None:
        raise ContractValidationError(
            "supply either method or predictions to compose_strategy, not both"
        )
    resolved_predictions = predictions
    if method is not None:
        resolved_request = request or PredictionRequest(
            market_data=market_data,
            instrument=market_data.instrument,
            settings={},
        )
        resolved_predictions = method.run(resolved_request)
    if resolved_predictions is not None and compatibility is not None:
        validate_signal_compatibility(market_data, resolved_predictions, compatibility)
    return strategy.run(market_data, resolved_predictions)


class SignalFollowingStrategy(Strategy):
    """Reusable single-asset Strategy consuming compatible decision-only signals."""

    def __init__(
        self,
        *,
        strategy_id: str = "signal_following",
        compatibility: SignalCompatibility | None = None,
        transaction_cost_rate: float = 0.0,
        currency: str | None = None,
    ):
        self.strategy_id = strategy_id
        self.compatibility = compatibility or SignalCompatibility()
        self.transaction_cost_rate = float(transaction_cost_rate)
        self.currency = currency

    def run(
        self,
        market_data: MarketData,
        predictions: PredictionBatch | None = None,
    ) -> StrategyResultBatch:
        signals: dict[date, tuple[Prediction, Selection]] = {}
        if predictions is not None:
            signals = validate_signal_compatibility(
                market_data, predictions, self.compatibility
            )
        elif not self.compatibility.allow_missing_signals:
            raise ContractValidationError("prediction signals are required")

        observations = market_data.observations
        dates = [obs.session_date for obs in observations]
        results: list[StrategyResult] = []
        previous_exposure = 0.0

        for idx, obs in enumerate(observations):
            session = obs.session_date
            target_end = dates[min(idx + 1, len(dates) - 1)]
            pair = signals.get(session)
            if pair is None:
                exposure = self.compatibility.non_accepted_exposure
            else:
                prediction, selection = pair
                if selection.status is not SelectionStatus.ACCEPTED:
                    exposure = self.compatibility.non_accepted_exposure
                elif prediction.prediction_type in ("binary_direction", "direction"):
                    exposure = 1.0 if prediction.prediction_value == 1 else 0.0
                elif prediction.prediction_type == "expected_return":
                    exposure = (
                        1.0
                        if prediction.prediction_value is not None
                        and float(prediction.prediction_value) > 0
                        else 0.0
                    )
                else:
                    raise ContractValidationError(
                        f"unsupported prediction_type {prediction.prediction_type!r}"
                    )
            turnover = abs(exposure - previous_exposure)
            cost = self.transaction_cost_rate * turnover
            results.append(
                StrategyResult(
                    result_id=f"{self.strategy_id}:{market_data.instrument}:{session.isoformat()}",
                    strategy_id=self.strategy_id,
                    instrument=market_data.instrument,
                    decision_time=session,
                    target_end=target_end,
                    target_exposure=exposure,
                    turnover=turnover,
                    transaction_cost=cost,
                    intended_execution_time=session if turnover > 0 else None,
                    currency=self.currency or market_data.price_unit,
                    diagnostics={
                        "has_signal": pair is not None,
                        "selection_status": pair[1].status.value
                        if pair is not None
                        else "missing",
                    },
                )
            )
            previous_exposure = exposure
        return StrategyResultBatch(tuple(results))
