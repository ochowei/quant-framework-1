"""Multi-asset market data alignment and common out-of-sample period contracts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from .contracts import (
    ContractValidationError,
    MarketData,
    Prediction,
    PredictionBatch,
    Selection,
)


def _as_date(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


@dataclass(frozen=True, slots=True)
class MultiAssetMarketData:
    """Collection of verified per-instrument MarketData records."""

    assets: Mapping[str, MarketData]
    currency: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.assets, Mapping) or not self.assets:
            raise ContractValidationError("assets must be a nonempty mapping")
        for instrument, data in self.assets.items():
            if not isinstance(data, MarketData):
                raise ContractValidationError(
                    f"assets[{instrument!r}] must be a MarketData instance"
                )
            if data.instrument != instrument:
                raise ContractValidationError(
                    f"assets key {instrument!r} does not match MarketData.instrument {data.instrument!r}"
                )
            if (
                self.currency is not None
                and data.price_unit is not None
                and data.price_unit != self.currency
            ):
                raise ContractValidationError(
                    f"asset {instrument!r} price_unit {data.price_unit!r} mismatches portfolio currency {self.currency!r}"
                )


@dataclass(frozen=True, slots=True)
class InstrumentCutoff:
    training_cutoff: date | datetime
    validation_cutoff: date | datetime

    def __post_init__(self) -> None:
        if _as_date(self.training_cutoff) > _as_date(self.validation_cutoff):
            raise ContractValidationError(
                "training_cutoff cannot follow validation_cutoff"
            )


@dataclass(frozen=True, slots=True)
class CommonEvaluationWindow:
    """Pre-committed common out-of-sample interval and per-instrument cutoffs."""

    common_start: date | datetime
    common_end: date | datetime
    instrument_cutoffs: Mapping[str, InstrumentCutoff]

    def __post_init__(self) -> None:
        start_day = _as_date(self.common_start)
        end_day = _as_date(self.common_end)
        if start_day > end_day:
            raise ContractValidationError("common_start cannot follow common_end")
        if (
            not isinstance(self.instrument_cutoffs, Mapping)
            or not self.instrument_cutoffs
        ):
            raise ContractValidationError(
                "instrument_cutoffs must be a nonempty mapping"
            )
        for instrument, cutoff in self.instrument_cutoffs.items():
            if not isinstance(cutoff, InstrumentCutoff):
                raise ContractValidationError(
                    f"instrument_cutoffs[{instrument!r}] must be an InstrumentCutoff"
                )
            if _as_date(cutoff.validation_cutoff) >= start_day:
                raise ContractValidationError(
                    f"instrument {instrument!r} validation_cutoff must precede common_start"
                )


@dataclass(frozen=True, slots=True)
class AlignedAssetCell:
    instrument: str
    session_date: date
    price: float | None
    available_at: date | datetime | None
    tradable_at: date | datetime | None
    status: str
    prediction: Prediction | None
    selection: Selection | None
    signal_status: str


@dataclass(frozen=True, slots=True)
class AlignedPortfolioSessions:
    schedule: tuple[date, ...]
    instruments: tuple[str, ...]
    sessions: Mapping[date, Mapping[str, AlignedAssetCell]]


def align_multi_asset_sessions(
    market_data: MultiAssetMarketData,
    *,
    schedule: Sequence[date],
    predictions: Mapping[str, PredictionBatch] | None = None,
    max_signal_age_days: int | None = None,
) -> AlignedPortfolioSessions:
    """Align multi-asset observations and signals over an explicit session schedule."""
    ordered_schedule = tuple(schedule)
    if not ordered_schedule or list(ordered_schedule) != sorted(set(ordered_schedule)):
        raise ContractValidationError("schedule must be nonempty, unique, and ordered")

    obs_by_asset = {
        instrument: {obs.session_date: obs for obs in data.observations}
        for instrument, data in market_data.assets.items()
    }
    signals_by_asset: dict[str, dict[date, tuple[Prediction, Selection]]] = {}
    if predictions is not None:
        for instrument, batch in predictions.items():
            if instrument not in market_data.assets:
                raise ContractValidationError(
                    f"predictions provided for unknown instrument {instrument!r}"
                )
            selections = {item.prediction_id: item for item in batch.selections}
            mapped: dict[date, tuple[Prediction, Selection]] = {}
            for pred in batch.predictions:
                if pred.instrument != instrument:
                    raise ContractValidationError(
                        f"prediction instrument {pred.instrument!r} mismatches {instrument!r}"
                    )
                decision_day = _as_date(pred.decision_time)
                if decision_day in mapped:
                    raise ContractValidationError(
                        f"duplicate signal for {instrument!r} on {decision_day.isoformat()}"
                    )
                mapped[decision_day] = (pred, selections[pred.prediction_id])
            signals_by_asset[instrument] = mapped

    sessions: dict[date, dict[str, AlignedAssetCell]] = {}
    instruments = tuple(market_data.assets.keys())
    for session in ordered_schedule:
        row: dict[str, AlignedAssetCell] = {}
        for instrument in instruments:
            obs = obs_by_asset[instrument].get(session)
            if obs is None:
                price = None
                available_at = None
                tradable_at = None
                price_status = "missing_price"
            else:
                price = obs.price
                available_at = obs.available_at
                tradable_at = obs.tradable_at
                price_status = "ok"

            pair = signals_by_asset.get(instrument, {}).get(session)
            if pair is None:
                prediction = None
                selection = None
                signal_status = "missing_signal"
            else:
                prediction, selection = pair
                if (
                    max_signal_age_days is not None
                    and (session - _as_date(prediction.information_cutoff)).days
                    > max_signal_age_days
                ):
                    signal_status = "stale_signal"
                else:
                    signal_status = selection.status.value

            row[instrument] = AlignedAssetCell(
                instrument=instrument,
                session_date=session,
                price=price,
                available_at=available_at,
                tradable_at=tradable_at,
                status=price_status,
                prediction=prediction,
                selection=selection,
                signal_status=signal_status,
            )
        sessions[session] = row

    return AlignedPortfolioSessions(
        schedule=ordered_schedule,
        instruments=instruments,
        sessions=sessions,
    )
