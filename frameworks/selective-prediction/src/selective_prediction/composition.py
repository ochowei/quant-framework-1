"""Signal compatibility validation and common strategy composition entrypoint."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from .contracts import (
    ContractValidationError,
    MarketData,
    PredictionBatch,
    SelectionStatus,
    StrategyResult,
    StrategyResultBatch,
)
from .interfaces import PredictionRequest, SelectivePredictionMethod, Strategy

ALL_SELECTION_STATUSES = frozenset(SelectionStatus)


@dataclass(frozen=True, slots=True)
class SignalCompatibility:
    """Explicit compatibility contract between a Strategy and PredictionBatch."""

    prediction_types: tuple[str, ...] = ("binary_direction", "direction")
    allowed_reliability_units: tuple[str, ...] | None = None
    allowed_frequencies: tuple[str, ...] = ("daily",)
    max_horizon_days: int | None = None
    require_known_availability: bool = False
    accepted_statuses: tuple[SelectionStatus, ...] = (SelectionStatus.ACCEPTED,)
    neutral_statuses: tuple[SelectionStatus, ...] = (
        SelectionStatus.REJECTED,
        SelectionStatus.ABSTAINED,
        SelectionStatus.NOT_APPLICABLE,
        SelectionStatus.NOT_A_CANDIDATE,
    )
    on_incompatible: str = "reject"

    def __post_init__(self) -> None:
        if not self.prediction_types:
            raise ContractValidationError("prediction_types must be nonempty")
        if self.on_incompatible not in ("reject", "ignore"):
            raise ContractValidationError(
                "on_incompatible must be either 'reject' or 'ignore'"
            )
        if self.max_horizon_days is not None and self.max_horizon_days < 1:
            raise ContractValidationError("max_horizon_days must be positive")
        accepted = set(self.accepted_statuses)
        neutral = set(self.neutral_statuses)
        if accepted & neutral:
            raise ContractValidationError(
                "accepted_statuses and neutral_statuses must not overlap"
            )
        if (accepted | neutral) != ALL_SELECTION_STATUSES:
            raise ContractValidationError(
                "SignalCompatibility must classify all five SP-029 SelectionStatus values"
            )


def _session_date(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


def validate_signal_compatibility(
    predictions: PredictionBatch,
    compatibility: SignalCompatibility,
    *,
    market_data: MarketData | None = None,
) -> PredictionBatch:
    """Validate or filter a PredictionBatch under declared SignalCompatibility."""
    if (
        market_data is not None
        and compatibility.allowed_frequencies
        and market_data.frequency not in compatibility.allowed_frequencies
    ):
        raise ContractValidationError(
            f"market frequency {market_data.frequency!r} is incompatible with strategy"
        )

    selection_by_id = {item.prediction_id: item for item in predictions.selections}
    kept_predictions = []
    kept_selections = []

    for prediction in predictions.predictions:
        selection = selection_by_id[prediction.prediction_id]
        reason: str | None = None

        if market_data is not None and prediction.instrument != market_data.instrument:
            reason = (
                f"signal instrument {prediction.instrument!r} does not match "
                f"market instrument {market_data.instrument!r}"
            )
        elif prediction.prediction_type not in compatibility.prediction_types:
            reason = (
                f"prediction_type {prediction.prediction_type!r} is incompatible "
                f"with allowed {compatibility.prediction_types!r}"
            )
        elif (
            compatibility.allowed_reliability_units is not None
            and prediction.reliability is not None
            and prediction.reliability.unit
            not in compatibility.allowed_reliability_units
        ):
            reason = (
                f"reliability unit {prediction.reliability.unit!r} is incompatible "
                f"with allowed {compatibility.allowed_reliability_units!r}"
            )
        elif compatibility.require_known_availability and (
            prediction.signal_available_at is None
        ):
            reason = (
                f"prediction {prediction.prediction_id!r} requires known "
                "signal_available_at"
            )
        elif (
            compatibility.max_horizon_days is not None
            and prediction.target_end is not None
        ):
            horizon_days = (
                _session_date(prediction.target_end)
                - _session_date(prediction.target_start)
            ).days
            if horizon_days > compatibility.max_horizon_days:
                reason = (
                    f"prediction horizon {horizon_days} days exceeds "
                    f"max_horizon_days={compatibility.max_horizon_days}"
                )

        if reason is not None:
            if compatibility.on_incompatible == "reject":
                raise ContractValidationError(reason)
            continue

        kept_predictions.append(prediction)
        kept_selections.append(selection)

    return PredictionBatch(
        tuple(kept_predictions),
        tuple(kept_selections),
        schema_version=predictions.schema_version,
    )


class CompatibleSignalStrategy(Strategy):
    """Reusable long-only Strategy consuming any compatible directional PredictionBatch.

    Accepted positive signals target full long exposure (1.0); accepted non-positive
    signals and all non-accepted or missing signals stay flat (0.0) and never default
    to a short or sell position.
    """

    def __init__(
        self,
        *,
        strategy_id: str = "compatible_directional_long",
        compatibility: SignalCompatibility | None = None,
        currency: str | None = None,
    ):
        if not isinstance(strategy_id, str) or not strategy_id.strip():
            raise ContractValidationError("strategy_id must be a non-empty string")
        self.strategy_id = strategy_id
        self.compatibility = compatibility or SignalCompatibility()
        self.currency = currency

    def run(
        self,
        market_data: MarketData,
        predictions: PredictionBatch | None = None,
    ) -> StrategyResultBatch:
        signals_by_session: dict[date, tuple[Any, SelectionStatus]] = {}
        if predictions is not None:
            checked = validate_signal_compatibility(
                predictions, self.compatibility, market_data=market_data
            )
            selection_by_id = {item.prediction_id: item for item in checked.selections}
            for prediction in checked.predictions:
                session = _session_date(prediction.decision_time)
                if session in signals_by_session:
                    raise ContractValidationError(
                        f"duplicate signal for session {session.isoformat()}"
                    )
                signals_by_session[session] = (
                    prediction.prediction_value,
                    selection_by_id[prediction.prediction_id].status,
                )

        observations = market_data.observations
        results: list[StrategyResult] = []
        previous_exposure = 0.0
        for index, obs in enumerate(observations):
            next_session = (
                observations[index + 1].session_date
                if index + 1 < len(observations)
                else obs.session_date
            )
            signal = signals_by_session.get(obs.session_date)
            if (
                signal is not None
                and signal[1] in self.compatibility.accepted_statuses
                and signal[0] == 1
            ):
                exposure = 1.0
                status_label = signal[1].value
            else:
                exposure = 0.0
                status_label = signal[1].value if signal is not None else "missing"
            turnover = abs(exposure - previous_exposure)
            results.append(
                StrategyResult(
                    result_id=(
                        f"{self.strategy_id}:{market_data.instrument}:"
                        f"{obs.session_date.isoformat()}"
                    ),
                    strategy_id=self.strategy_id,
                    instrument=market_data.instrument,
                    decision_time=obs.session_date,
                    target_end=next_session,
                    target_exposure=exposure,
                    turnover=turnover,
                    transaction_cost=0.0,
                    currency=self.currency or market_data.price_unit,
                    diagnostics={
                        "signal_status": status_label,
                        "signal_available_at": (
                            obs.available_at.isoformat()
                            if obs.available_at is not None
                            else None
                        ),
                    },
                )
            )
            previous_exposure = exposure
        return StrategyResultBatch(tuple(results))


@dataclass(frozen=True, slots=True)
class ComposedStrategyRun:
    """Result container emitted by the common strategy composition entrypoint."""

    market_data: MarketData
    predictions: PredictionBatch | None
    strategy_results: StrategyResultBatch
    method_id: str | None
    strategy_ids: tuple[str, ...]


def compose_strategy_run(
    *,
    market_data: MarketData,
    strategy: Strategy,
    method: SelectivePredictionMethod | None = None,
    method_settings: Mapping[str, Any] | None = None,
    predictions: PredictionBatch | None = None,
    compatibility: SignalCompatibility | None = None,
    decision_times: tuple[date | datetime, ...] = (),
) -> ComposedStrategyRun:
    """Compose an optional SelectivePredictionMethod with any Strategy via shared contracts."""
    if method is not None and predictions is not None:
        raise ContractValidationError(
            "supply either method or predictions, not both simultaneously"
        )

    batch = predictions
    if method is not None:
        request = PredictionRequest(
            market_data=market_data,
            instrument=market_data.instrument,
            settings=dict(method_settings or {}),
            decision_times=decision_times,
        )
        batch = method.run(request)

    effective_compatibility = compatibility or getattr(strategy, "compatibility", None)
    if batch is not None and effective_compatibility is not None:
        batch = validate_signal_compatibility(
            batch, effective_compatibility, market_data=market_data
        )

    strategy_results = (
        strategy.run(market_data) if batch is None else strategy.run(market_data, batch)
    )
    method_id = (
        batch.predictions[0].method_id
        if batch is not None and batch.predictions
        else None
    )
    strategy_ids = tuple(
        dict.fromkeys(item.strategy_id for item in strategy_results.results)
    )
    return ComposedStrategyRun(
        market_data=market_data,
        predictions=batch,
        strategy_results=strategy_results,
        method_id=method_id,
        strategy_ids=strategy_ids,
    )
