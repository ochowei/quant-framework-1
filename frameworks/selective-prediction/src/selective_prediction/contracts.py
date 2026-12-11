"""Validated, method-neutral contracts for selective prediction.

Decision records deliberately contain no realized outcome fields. Outcomes are
joined separately after their labels have matured.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass
from datetime import UTC, date, datetime, timedelta
from enum import Enum
from itertools import pairwise
from typing import Any


class ContractValidationError(ValueError):
    """Raised when a shared contract contains invalid or contradictory data."""


def _identifier(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ContractValidationError(f"{field} must be a non-empty string")


def _time(value: date | datetime | None, field: str, *, optional: bool = False) -> None:
    if value is None and optional:
        return
    if not isinstance(value, date):
        raise ContractValidationError(
            f"{field} must be a date or timezone-aware datetime"
        )
    if isinstance(value, datetime) and (
        value.tzinfo is None or value.utcoffset() is None
    ):
        raise ContractValidationError(f"{field} must be timezone-aware")


def _finite(value: float | None, field: str, *, optional: bool = False) -> None:
    if value is None and optional:
        return
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise ContractValidationError(f"{field} must be a finite number")
    if not math.isfinite(value):
        raise ContractValidationError(f"{field} must be finite")


def _utc_instant(
    value: datetime | None, field: str, *, optional: bool = False
) -> datetime | None:
    if value is None and optional:
        return None
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ContractValidationError(f"{field} must be a timezone-aware timestamp")
    return value.astimezone(UTC)


def _numeric_close(candidate: float, reference: float) -> bool:
    return abs(candidate - reference) <= 1e-8 + 1e-6 * abs(reference)


def _not_after(left: date | datetime, right: date | datetime, field: str) -> bool:
    if isinstance(left, datetime) != isinstance(right, datetime):
        raise ContractValidationError(
            f"{field} values must use the same date/time precision"
        )
    return left <= right


def _json_value(value: Any, field: str) -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        _finite(value, field)
        return
    if isinstance(value, (date, datetime)):
        _time(value, field)
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _json_value(item, f"{field}[{index}]")
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ContractValidationError(f"{field} keys must be strings")
            _json_value(item, f"{field}.{key}")
        return
    raise ContractValidationError(f"{field} must contain JSON-compatible values")


@dataclass(frozen=True, slots=True)
class MarketObservation:
    session_date: date
    price: float
    observed_at: date | datetime | None = None
    available_at: date | datetime | None = None
    tradable_at: date | datetime | None = None

    def __post_init__(self) -> None:
        _time(self.session_date, "session_date")
        if isinstance(self.session_date, datetime):
            raise ContractValidationError("session_date must be a date")
        _finite(self.price, "price")
        if self.price <= 0:
            raise ContractValidationError("price must be positive")
        for name in ("observed_at", "available_at", "tradable_at"):
            _time(getattr(self, name), name, optional=True)


@dataclass(frozen=True, slots=True)
class MarketData:
    instrument: str
    observations: tuple[MarketObservation, ...]
    source_id: str
    dataset_id: str | None
    snapshot_id: str | None
    member: str | None
    input_sha256: str
    price_field: str
    frequency: str
    price_unit: str | None = None
    adjustment_semantics: str | None = None

    def __post_init__(self) -> None:
        for name in ("instrument", "source_id", "price_field", "frequency"):
            _identifier(getattr(self, name), name)
        if (self.dataset_id is None) != (self.snapshot_id is None):
            raise ContractValidationError(
                "dataset_id and snapshot_id must be supplied together"
            )
        if self.snapshot_id is not None:
            for name in ("dataset_id", "snapshot_id"):
                _identifier(getattr(self, name), name)
        if self.member is not None:
            _identifier(self.member, "member")
        if not isinstance(self.input_sha256, str) or not re.fullmatch(
            r"[0-9a-fA-F]{64}", self.input_sha256
        ):
            raise ContractValidationError(
                "input_sha256 must be a 64-character SHA-256 digest"
            )
        if not self.observations:
            raise ContractValidationError("observations must not be empty")
        if any(not isinstance(item, MarketObservation) for item in self.observations):
            raise ContractValidationError(
                "observations must contain MarketObservation records"
            )
        dates = [item.session_date for item in self.observations]
        if any(isinstance(item, datetime) for item in dates):
            raise ContractValidationError("session_date must be a date")
        if dates != sorted(dates) or len(set(dates)) != len(dates):
            raise ContractValidationError(
                "observations session_date values must be unique and ordered"
            )


@dataclass(frozen=True, slots=True)
class ReliabilityEstimate:
    name: str
    value: float | None
    unit: str

    def __post_init__(self) -> None:
        _identifier(self.name, "name")
        _identifier(self.unit, "unit")
        _finite(self.value, "value", optional=True)


@dataclass(frozen=True, slots=True)
class Prediction:
    prediction_id: str
    instrument: str
    method_id: str
    variant_id: str
    decision_time: date | datetime
    information_cutoff: date | datetime
    training_cutoff: date | datetime | None
    target_start: date | datetime
    target_end: date | datetime | None
    prediction_type: str
    prediction_value: Any
    reliability: ReliabilityEstimate | None = None
    diagnostics: Mapping[str, Any] | None = None
    signal_available_at: datetime | None = None
    model_revision: str | None = None
    threshold_revision: str | None = None

    def __post_init__(self) -> None:
        for name in (
            "prediction_id",
            "instrument",
            "method_id",
            "variant_id",
            "prediction_type",
        ):
            _identifier(getattr(self, name), name)
        for name in ("model_revision", "threshold_revision"):
            value = getattr(self, name)
            if value is not None:
                _identifier(value, name)
        for name in ("decision_time", "information_cutoff", "target_start"):
            _time(getattr(self, name), name)
        for name in ("training_cutoff", "target_end"):
            _time(getattr(self, name), name, optional=True)
        if not _not_after(
            self.information_cutoff,
            self.decision_time,
            "information_cutoff/decision_time",
        ):
            raise ContractValidationError(
                "information_cutoff cannot follow decision_time"
            )
        if self.training_cutoff is not None and not _not_after(
            self.training_cutoff,
            self.information_cutoff,
            "training_cutoff/information_cutoff",
        ):
            raise ContractValidationError(
                "training_cutoff cannot follow information_cutoff"
            )
        if self.target_end is not None and _not_after(
            self.target_end, self.target_start, "target_end/target_start"
        ):
            raise ContractValidationError("target_end must follow target_start")
        if self.reliability is not None and not isinstance(
            self.reliability, ReliabilityEstimate
        ):
            raise ContractValidationError(
                "reliability must be a ReliabilityEstimate or null"
            )
        if self.diagnostics is None:
            object.__setattr__(self, "diagnostics", {})
        if not isinstance(self.diagnostics, Mapping):
            raise ContractValidationError("diagnostics must be an object")
        forbidden = {
            "actual_return",
            "actual_direction",
            "actual_label",
            "realized",
            "outcome",
            "label_matured_at",
        }
        if forbidden.intersection(self.diagnostics):
            raise ContractValidationError(
                "diagnostics cannot contain realized outcome fields"
            )
        _json_value(self.prediction_value, "prediction_value")
        _json_value(self.diagnostics, "diagnostics")
        if self.prediction_type == "expected_return":
            _finite(self.prediction_value, "prediction_value", optional=True)
        elif self.prediction_type == "binary_direction":
            if self.prediction_value is not None and (
                isinstance(self.prediction_value, bool)
                or self.prediction_value not in (0, 1)
            ):
                raise ContractValidationError(
                    "prediction_value for binary_direction must be 0, 1, or null"
                )
            labels = self.diagnostics.get("class_labels")
            if not isinstance(labels, Mapping) or not {"0", "1"}.issubset(labels):
                raise ContractValidationError(
                    "diagnostics.class_labels must declare binary_direction labels"
                )
        elif self.prediction_type == "direction":
            if self.prediction_value is not None and (
                isinstance(self.prediction_value, bool)
                or self.prediction_value not in (-1, 1)
            ):
                raise ContractValidationError(
                    "prediction_value for direction must be -1, 1, or null"
                )
        elif self.prediction_type == "probability_distribution":
            if (
                not isinstance(self.prediction_value, Mapping)
                or not self.prediction_value
            ):
                raise ContractValidationError(
                    "prediction_value for probability_distribution must be a nonempty object"
                )
            probabilities = list(self.prediction_value.values())
            if any(
                isinstance(probability, bool)
                or not isinstance(probability, (int, float))
                for probability in probabilities
            ):
                raise ContractValidationError(
                    "probability_distribution values must be finite numbers"
                )
            if not math.isclose(sum(probabilities), 1.0, rel_tol=0.0, abs_tol=1e-8):
                raise ContractValidationError(
                    "probability_distribution values must sum to one within 1e-8"
                )


class SelectionStatus(str, Enum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    ABSTAINED = "abstained"
    NOT_APPLICABLE = "not_applicable"
    NOT_A_CANDIDATE = "not_a_candidate"


@dataclass(frozen=True, slots=True)
class Selection:
    prediction_id: str
    status: SelectionStatus | str
    reason: str
    diagnostics: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        _identifier(self.prediction_id, "prediction_id")
        _identifier(self.reason, "reason")
        try:
            object.__setattr__(self, "status", SelectionStatus(self.status))
        except ValueError as exc:
            raise ContractValidationError(
                "status is not a supported SelectionStatus"
            ) from exc
        if self.diagnostics is None:
            object.__setattr__(self, "diagnostics", {})
        if not isinstance(self.diagnostics, Mapping):
            raise ContractValidationError("diagnostics must be an object")
        _json_value(self.diagnostics, "diagnostics")


@dataclass(frozen=True, slots=True)
class PredictionBatch:
    predictions: tuple[Prediction, ...]
    selections: tuple[Selection, ...]
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.schema_version not in (1, 2):
            raise ContractValidationError("schema_version must be 1 or 2")
        for item in self.predictions:
            if self.schema_version == 1:
                if any(
                    value is not None
                    for value in (
                        item.signal_available_at,
                        item.model_revision,
                        item.threshold_revision,
                    )
                ):
                    raise ContractValidationError(
                        "version 1 predictions cannot contain version 2 provenance"
                    )
                continue
            for name in ("decision_time", "information_cutoff"):
                value = getattr(item, name)
                if not isinstance(value, datetime):
                    raise ContractValidationError(
                        f"schema_version 2 {name} must be a timezone-aware timestamp"
                    )
            if item.training_cutoff is not None and not isinstance(
                item.training_cutoff, datetime
            ):
                raise ContractValidationError(
                    "schema_version 2 training_cutoff must be a timezone-aware timestamp"
                )
            available_at = item.signal_available_at
            if available_at is not None and (
                not isinstance(available_at, datetime)
                or available_at.tzinfo is None
                or available_at.utcoffset() != timedelta(0)
            ):
                raise ContractValidationError(
                    "signal_available_at must be a timezone-aware UTC timestamp or null"
                )
        prediction_ids = [item.prediction_id for item in self.predictions]
        selection_ids = [item.prediction_id for item in self.selections]
        if len(set(prediction_ids)) != len(prediction_ids):
            raise ContractValidationError(
                "prediction_id values must be unique in predictions"
            )
        if len(set(selection_ids)) != len(selection_ids):
            raise ContractValidationError(
                "prediction_id values must be unique in selections"
            )
        if set(prediction_ids) != set(selection_ids):
            raise ContractValidationError(
                "predictions and selections must have matching prediction_id values"
            )
        status_by_id = {item.prediction_id: item.status for item in self.selections}
        for item in self.predictions:
            if (
                item.prediction_value is None
                and status_by_id[item.prediction_id] is not SelectionStatus.ABSTAINED
            ):
                raise ContractValidationError(
                    "prediction_value may be null only for an abstained prediction"
                )


@dataclass(frozen=True, slots=True)
class Outcome:
    prediction_id: str
    target_observed_start: date | datetime
    target_observed_end: date | datetime | None
    realized_return: float | None
    realized_direction: int | None
    realized_label: Any
    label_matured_at: date | datetime | None
    outcome_available_at: date | datetime | None

    def __post_init__(self) -> None:
        _identifier(self.prediction_id, "prediction_id")
        _time(self.target_observed_start, "target_observed_start")
        for name in ("target_observed_end", "label_matured_at", "outcome_available_at"):
            _time(getattr(self, name), name, optional=True)
        _finite(self.realized_return, "realized_return", optional=True)
        if self.realized_direction is not None and (
            isinstance(self.realized_direction, bool)
            or self.realized_direction not in (-1, 0, 1)
        ):
            raise ContractValidationError(
                "realized_direction must be -1, 0, 1, or null"
            )
        _json_value(self.realized_label, "realized_label")
        has_realized = any(
            value is not None
            for value in (
                self.realized_return,
                self.realized_direction,
                self.realized_label,
            )
        )
        if has_realized and self.target_observed_end is None:
            raise ContractValidationError(
                "target_observed_end is required for realized values"
            )
        if has_realized and self.label_matured_at is None:
            raise ContractValidationError(
                "label_matured_at is required for realized values"
            )
        if self.target_observed_end is not None and _not_after(
            self.target_observed_end,
            self.target_observed_start,
            "target_observed_start/target_observed_end",
        ):
            raise ContractValidationError(
                "target_observed_end must follow target_observed_start"
            )
        if (
            self.label_matured_at is not None
            and self.target_observed_end is not None
            and not _not_after(
                self.target_observed_end,
                self.label_matured_at,
                "target_observed_end/label_matured_at",
            )
        ):
            raise ContractValidationError(
                "label_matured_at cannot precede target_observed_end"
            )
        if (
            self.outcome_available_at is not None
            and self.label_matured_at is not None
            and not _not_after(
                self.label_matured_at,
                self.outcome_available_at,
                "label_matured_at/outcome_available_at",
            )
        ):
            raise ContractValidationError(
                "outcome_available_at cannot precede label_matured_at"
            )


@dataclass(frozen=True, slots=True)
class OutcomeBatch:
    outcomes: tuple[Outcome, ...]

    def __post_init__(self) -> None:
        ids = [item.prediction_id for item in self.outcomes]
        if len(set(ids)) != len(ids):
            raise ContractValidationError(
                "prediction_id values must be unique in outcomes"
            )


def validate_outcome_links(
    predictions: PredictionBatch, outcomes: OutcomeBatch
) -> None:
    known = {item.prediction_id for item in predictions.predictions}
    for item in outcomes.outcomes:
        if item.prediction_id not in known:
            raise ContractValidationError(
                f"outcome prediction_id {item.prediction_id!r} has no matching prediction"
            )


def _validate_signal_availability(predictions: PredictionBatch) -> None:
    """Reject v2 predictions whose actual availability cannot precede decisions."""
    if predictions.schema_version == 1:
        return
    for item in predictions.predictions:
        if item.signal_available_at is None:
            raise ContractValidationError(
                "signal_available_at is unknown; version 2 signals cannot be used"
            )
        if not isinstance(item.decision_time, datetime):
            raise ContractValidationError(
                "decision_time must be a timezone-aware timestamp to compare "
                "signal_available_at"
            )
        decision_time = item.decision_time.astimezone(UTC)
        if item.signal_available_at > decision_time:
            raise ContractValidationError("signal_available_at follows decision_time")


@dataclass(frozen=True, slots=True)
class Metric:
    name: str
    value: float | None
    numerator: float | int | None = None
    denominator: float | int | None = None
    denominator_definition: str | None = None
    method_id: str | None = None
    variant_id: str | None = None
    cohort_id: str | None = None
    window_id: str | None = None
    strategy_id: str | None = None
    portfolio_id: str | None = None

    def __post_init__(self) -> None:
        _identifier(self.name, "name")
        _finite(self.value, "value", optional=True)
        _finite(self.numerator, "numerator", optional=True)
        _finite(self.denominator, "denominator", optional=True)
        if self.denominator is not None:
            _identifier(self.denominator_definition, "denominator_definition")
            if self.denominator == 0 and self.value is not None:
                raise ContractValidationError(
                    "value must be null when denominator is zero"
                )
        for name in (
            "method_id",
            "variant_id",
            "cohort_id",
            "window_id",
            "strategy_id",
            "portfolio_id",
        ):
            value = getattr(self, name)
            if value is not None:
                _identifier(value, name)


@dataclass(frozen=True, slots=True)
class Metrics:
    items: tuple[Metric, ...]
    schema_version: int = 1
    currency: str | None = None

    def __post_init__(self) -> None:
        if self.schema_version not in (1, 2):
            raise ContractValidationError("schema_version must be 1 or 2")
        if self.schema_version == 1 and self.currency is not None:
            raise ContractValidationError("version 1 metrics cannot declare currency")
        if self.currency is not None:
            _identifier(self.currency, "currency")
        for item in self.items:
            if self.schema_version == 1:
                if item.strategy_id is not None or item.portfolio_id is not None:
                    raise ContractValidationError(
                        "version 1 metrics cannot contain version 2 identities"
                    )
                continue
            if item.portfolio_id is not None and item.strategy_id is None:
                raise ContractValidationError("portfolio metrics require strategy_id")
            if item.method_id is None and item.strategy_id is None:
                raise ContractValidationError(
                    "version 2 metrics require method or strategy identity"
                )
        if (
            self.schema_version == 2
            and any(item.portfolio_id is not None for item in self.items)
            and self.currency is None
        ):
            raise ContractValidationError(
                "version 2 portfolio metrics require currency"
            )
        if self.schema_version == 1:
            keys = [
                (
                    item.name,
                    item.method_id,
                    item.variant_id,
                    item.cohort_id,
                    item.window_id,
                )
                for item in self.items
            ]
        else:
            keys = [
                (
                    item.name,
                    item.method_id,
                    item.strategy_id,
                    item.portfolio_id,
                    item.variant_id,
                    item.cohort_id,
                    item.window_id,
                )
                for item in self.items
            ]
        if len(set(keys)) != len(keys):
            raise ContractValidationError("metric keys must be unique")


@dataclass(frozen=True, slots=True)
class StrategyResult:
    result_id: str
    strategy_id: str
    instrument: str
    decision_time: date | datetime
    target_end: date | datetime
    target_exposure: float
    turnover: float
    transaction_cost: float
    intended_execution_time: date | datetime | None = None
    intended_execution_price: float | None = None
    actual_execution_time: date | datetime | None = None
    actual_execution_price: float | None = None
    actual_exposure: float | None = None
    asset_value: float | None = None
    cash_value: float | None = None
    total_value: float | None = None
    realized_return: float | None = None
    currency: str | None = None
    diagnostics: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        for name in ("result_id", "strategy_id", "instrument"):
            _identifier(getattr(self, name), name)
        for name in ("decision_time", "target_end"):
            _time(getattr(self, name), name)
        for name in ("intended_execution_time", "actual_execution_time"):
            _time(getattr(self, name), name, optional=True)
        if not _not_after(
            self.decision_time, self.target_end, "decision_time/target_end"
        ):
            raise ContractValidationError("target_end must not precede decision_time")
        for name in (
            "target_exposure",
            "turnover",
            "transaction_cost",
            "intended_execution_price",
            "actual_execution_price",
            "actual_exposure",
            "asset_value",
            "cash_value",
            "total_value",
            "realized_return",
        ):
            _finite(getattr(self, name), name, optional=True)
        if not 0 <= self.target_exposure <= 1:
            raise ContractValidationError(
                "target_exposure must be between zero and one"
            )
        if self.actual_exposure is not None and not 0 <= self.actual_exposure <= 1:
            raise ContractValidationError(
                "actual_exposure must be between zero and one"
            )
        if self.turnover < 0 or self.transaction_cost < 0:
            raise ContractValidationError(
                "turnover and transaction_cost must be nonnegative"
            )
        for name in ("intended_execution_price", "actual_execution_price"):
            value = getattr(self, name)
            if value is not None and value <= 0:
                raise ContractValidationError(f"{name} must be positive")
        if self.currency is not None:
            _identifier(self.currency, "currency")
        if self.diagnostics is None:
            object.__setattr__(self, "diagnostics", {})
        if not isinstance(self.diagnostics, Mapping):
            raise ContractValidationError("diagnostics must be an object")
        _json_value(self.diagnostics, "diagnostics")


@dataclass(frozen=True, slots=True)
class StrategyResultBatch:
    results: tuple[StrategyResult, ...]
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ContractValidationError("schema_version must be 1")
        ids = [item.result_id for item in self.results]
        if len(set(ids)) != len(ids):
            raise ContractValidationError("result_id values must be unique")


@dataclass(frozen=True, slots=True)
class PortfolioMarketMember:
    market_data: MarketData
    oos_start: datetime
    oos_end: datetime
    calendar_id: str
    calendar_version: str
    expected_session_closes: tuple[datetime, ...]
    training_cutoff: datetime | None = None
    validation_cutoff: datetime | None = None
    execution_market_data: MarketData | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.market_data, MarketData):
            raise ContractValidationError("market_data must be MarketData")
        if self.market_data.frequency.casefold() != "daily":
            raise ContractValidationError("portfolio members must use daily MarketData")
        for name in ("calendar_id", "calendar_version"):
            _identifier(getattr(self, name), name)

        start = _utc_instant(self.oos_start, "oos_start")
        end = _utc_instant(self.oos_end, "oos_end")
        if start > end:
            raise ContractValidationError("oos_start must not follow oos_end")
        object.__setattr__(self, "oos_start", start)
        object.__setattr__(self, "oos_end", end)

        for name in ("training_cutoff", "validation_cutoff"):
            cutoff = _utc_instant(getattr(self, name), name, optional=True)
            if cutoff is not None:
                if cutoff >= start:
                    raise ContractValidationError(f"{name} must precede oos_start")
                object.__setattr__(self, name, cutoff)
        if (
            self.training_cutoff is not None
            and self.validation_cutoff is not None
            and self.training_cutoff > self.validation_cutoff
        ):
            raise ContractValidationError(
                "training_cutoff must not follow validation_cutoff"
            )

        try:
            expected = tuple(
                _utc_instant(value, "expected_session_closes")
                for value in self.expected_session_closes
            )
        except TypeError as exc:
            raise ContractValidationError(
                "expected_session_closes must be an ordered collection"
            ) from exc
        if any(left >= right for left, right in pairwise(expected)):
            raise ContractValidationError(
                "expected_session_closes must be unique and ordered"
            )
        if any(value < start or value > end for value in expected):
            raise ContractValidationError(
                "expected_session_closes must lie within the member OOS interval"
            )
        object.__setattr__(self, "expected_session_closes", expected)
        execution = self.execution_market_data
        if execution is not None:
            if not isinstance(execution, MarketData):
                raise ContractValidationError(
                    "execution_market_data must be MarketData"
                )
            if execution.instrument != self.market_data.instrument:
                raise ContractValidationError(
                    "execution_market_data instrument must match market_data"
                )
            if execution.frequency.casefold() != "daily":
                raise ContractValidationError(
                    "execution_market_data must use daily frequency"
                )
            if execution.price_field != "Open":
                raise ContractValidationError(
                    'execution_market_data price_field must be "Open"'
                )
            if (
                execution.price_unit is None
                or not execution.price_unit.strip()
                or execution.price_unit != self.market_data.price_unit
            ):
                raise ContractValidationError(
                    "execution_market_data must use the same known price_unit"
                )
            expected_dates = {close.date() for close in expected}
            if expected_dates:
                first, last = min(expected_dates), max(expected_dates)
                if any(
                    first <= observation.session_date <= last
                    and observation.session_date not in expected_dates
                    for observation in execution.observations
                ):
                    raise ContractValidationError(
                        "execution_market_data session_date keys must match the declared calendar"
                    )
        object.__setattr__(self, "execution_market_data", execution)


@dataclass(frozen=True, slots=True)
class PortfolioMarketData:
    portfolio_id: str
    members: tuple[PortfolioMarketMember, ...]
    common_oos_start: datetime
    common_oos_end: datetime

    def __post_init__(self) -> None:
        _identifier(self.portfolio_id, "portfolio_id")
        try:
            members = tuple(self.members)
        except TypeError as exc:
            raise ContractValidationError(
                "members must be an ordered collection"
            ) from exc
        if len(members) < 2 or any(
            not isinstance(member, PortfolioMarketMember) for member in members
        ):
            raise ContractValidationError(
                "members must contain at least two PortfolioMarketMember values"
            )
        instruments = [member.market_data.instrument for member in members]
        if len(set(instruments)) != len(instruments):
            raise ContractValidationError("portfolio instrument IDs must be unique")

        units = [member.market_data.price_unit for member in members]
        if (
            any(unit is None or not unit.strip() for unit in units)
            or len(set(units)) != 1
        ):
            raise ContractValidationError(
                "portfolio members must declare the same known price_unit"
            )

        start = _utc_instant(self.common_oos_start, "common_oos_start")
        end = _utc_instant(self.common_oos_end, "common_oos_end")
        expected_start = max(member.oos_start for member in members)
        expected_end = min(member.oos_end for member in members)
        if expected_start > expected_end:
            raise ContractValidationError(
                "member OOS intervals have an empty intersection"
            )
        if start != expected_start or end != expected_end:
            raise ContractValidationError(
                "common OOS period must equal the exact inclusive member intersection"
            )
        object.__setattr__(self, "members", members)
        object.__setattr__(self, "common_oos_start", start)
        object.__setattr__(self, "common_oos_end", end)

        for member in members:
            if any(
                close < start or close > end for close in member.expected_session_closes
            ):
                raise ContractValidationError(
                    "expected session closes must lie within the common OOS period"
                )
            for close in member.expected_session_closes:
                matches = [
                    observation
                    for observation in member.market_data.observations
                    if isinstance(observation.observed_at, datetime)
                    and _utc_instant(observation.observed_at, "observed_at") == close
                ]
                if len(matches) != 1:
                    raise ContractValidationError(
                        "each expected session close must match exactly one observation"
                    )
            for observation in member.market_data.observations:
                observed_at = observation.observed_at
                if not isinstance(observed_at, datetime):
                    continue
                observed_instant = _utc_instant(observed_at, "observed_at")
                if start <= observed_instant <= end and (
                    observed_instant not in member.expected_session_closes
                ):
                    raise ContractValidationError(
                        "every observed close in the common period must be expected"
                    )

    @property
    def price_unit(self) -> str:
        return self.members[0].market_data.price_unit

    def member_for(self, instrument: str) -> PortfolioMarketMember:
        for member in self.members:
            if member.market_data.instrument == instrument:
                return member
        raise ContractValidationError(
            f"instrument {instrument!r} is not a portfolio member"
        )

    def align_price(
        self, instrument: str, decision_time: datetime
    ) -> MarketObservation:
        decision = _utc_instant(decision_time, "decision_time")
        if not self.common_oos_start <= decision <= self.common_oos_end:
            raise ContractValidationError(
                "decision_time must lie within the common OOS period"
            )
        member = self.member_for(instrument)
        candidates = []
        for observation in member.market_data.observations:
            observed_at = observation.observed_at
            available_at = observation.available_at
            if not isinstance(observed_at, datetime) or not isinstance(
                available_at, datetime
            ):
                continue
            observed = _utc_instant(observed_at, "observed_at")
            available = _utc_instant(available_at, "available_at")
            if observed <= decision and available <= decision:
                candidates.append((observed, available, observation))
        if not candidates:
            raise ContractValidationError(
                f"no {instrument} price is provably available at decision_time"
            )
        latest_time = max(item[0] for item in candidates)
        latest = [item for item in candidates if item[0] == latest_time]
        if len(latest) != 1:
            raise ContractValidationError(
                f"multiple {instrument} prices share the latest observation time"
            )
        return latest[0][2]

    def validate_predictions(self, predictions: PredictionBatch) -> None:
        if not isinstance(predictions, PredictionBatch):
            raise ContractValidationError("predictions must be PredictionBatch")
        member_ids = {member.market_data.instrument for member in self.members}
        pairs = set()
        for prediction in predictions.predictions:
            decision = _utc_instant(prediction.decision_time, "decision_time")
            if prediction.instrument not in member_ids:
                raise ContractValidationError(
                    "prediction instrument is not a portfolio member"
                )
            if not self.common_oos_start <= decision <= self.common_oos_end:
                raise ContractValidationError(
                    "prediction decision_time must lie within the common OOS period"
                )
            key = (prediction.instrument, prediction.prediction_id)
            if key in pairs:
                raise ContractValidationError(
                    "instrument/prediction_id associations must be unique"
                )
            pairs.add(key)

    def validate_result_batch(self, results: PortfolioStrategyResultBatch) -> None:
        if not isinstance(results, PortfolioStrategyResultBatch):
            raise ContractValidationError(
                "results must be PortfolioStrategyResultBatch"
            )
        if results.portfolio_id != self.portfolio_id:
            raise ContractValidationError("portfolio_id does not match market data")
        if results.currency != self.price_unit:
            raise ContractValidationError(
                "result currency must match the members' common price_unit"
            )
        member_ids = {member.market_data.instrument for member in self.members}
        for result in results.results:
            if not self.common_oos_start <= result.decision_time <= self.common_oos_end:
                raise ContractValidationError(
                    "portfolio result decision_time must lie within the common OOS period"
                )
            if any(
                position.instrument not in member_ids for position in result.positions
            ):
                raise ContractValidationError(
                    "portfolio result position instrument is not a member"
                )


@dataclass(frozen=True, slots=True)
class PortfolioTradeResult:
    trade_id: str
    instrument: str
    action: str
    executed_at: datetime
    quantity: float
    reference_price: float
    execution_price: float
    commission_amount: float = 0.0
    slippage_amount: float = 0.0
    prediction_id: str | None = None
    method_id: str | None = None
    variant_id: str | None = None
    model_revision: str | None = None
    threshold_revision: str | None = None
    signal_available_at: datetime | None = None

    def __post_init__(self) -> None:
        for name in ("trade_id", "instrument"):
            _identifier(getattr(self, name), name)
        actions = {
            "open_long": 1,
            "increase_long": 1,
            "reduce_long": -1,
            "close_long": -1,
            "open_short": -1,
            "increase_short": -1,
            "reduce_short": 1,
            "close_short": 1,
        }
        if self.action not in actions:
            raise ContractValidationError("unsupported portfolio trade action")
        executed = _utc_instant(self.executed_at, "executed_at")
        available = _utc_instant(
            self.signal_available_at, "signal_available_at", optional=True
        )
        object.__setattr__(self, "executed_at", executed)
        object.__setattr__(self, "signal_available_at", available)
        for name in ("quantity", "reference_price", "execution_price"):
            _finite(getattr(self, name), name)
        if self.quantity == 0 or self.quantity * actions[self.action] <= 0:
            raise ContractValidationError(
                "trade quantity sign must match the trade action"
            )
        if self.reference_price <= 0 or self.execution_price <= 0:
            raise ContractValidationError("trade prices must be positive")
        for name in ("commission_amount", "slippage_amount"):
            _finite(getattr(self, name), name)
            if getattr(self, name) < 0:
                raise ContractValidationError(f"{name} must be nonnegative")
        for name in (
            "prediction_id",
            "method_id",
            "variant_id",
            "model_revision",
            "threshold_revision",
        ):
            value = getattr(self, name)
            if value is not None:
                _identifier(value, name)


@dataclass(frozen=True, slots=True)
class PortfolioPositionResult:
    position_id: str
    instrument: str
    target_weight: float
    actual_weight: float
    quantity: float = 0.0
    mark_price: float | None = None
    price_observed_at: datetime | None = None
    price_available_at: datetime | None = None
    executed_trade: PortfolioTradeResult | None = None

    def __post_init__(self) -> None:
        _identifier(self.position_id, "position_id")
        _identifier(self.instrument, "instrument")
        _finite(self.target_weight, "target_weight")
        _finite(self.actual_weight, "actual_weight")
        _finite(self.quantity, "quantity")
        if self.mark_price is not None:
            _finite(self.mark_price, "mark_price")
            if self.mark_price <= 0:
                raise ContractValidationError("mark_price must be positive")
        for name in ("price_observed_at", "price_available_at"):
            value = _utc_instant(getattr(self, name), name, optional=True)
            object.__setattr__(self, name, value)
        if self.executed_trade is not None and (
            not isinstance(self.executed_trade, PortfolioTradeResult)
            or self.executed_trade.instrument != self.instrument
        ):
            raise ContractValidationError(
                "executed_trade must describe the same portfolio instrument"
            )


@dataclass(frozen=True, slots=True)
class PortfolioStrategyResult:
    result_id: str
    decision_time: datetime
    nav: float
    free_cash: float
    restricted_short_collateral: float
    gross_exposure: float
    net_exposure: float
    positions: tuple[PortfolioPositionResult, ...]
    turnover: float = 0.0
    transaction_cost: float = 0.0
    financing_cost: float = 0.0
    cash_return: float = 0.0

    def __post_init__(self) -> None:
        _identifier(self.result_id, "result_id")
        decision = _utc_instant(self.decision_time, "decision_time")
        object.__setattr__(self, "decision_time", decision)
        for name in (
            "nav",
            "free_cash",
            "restricted_short_collateral",
            "gross_exposure",
            "net_exposure",
            "turnover",
            "transaction_cost",
            "financing_cost",
            "cash_return",
        ):
            _finite(getattr(self, name), name)
        if self.nav <= 0:
            raise ContractValidationError("nav must be positive")
        if self.free_cash < 0 or self.restricted_short_collateral < 0:
            raise ContractValidationError("cash values must be nonnegative")
        if self.gross_exposure < 0:
            raise ContractValidationError("gross_exposure must be nonnegative")
        if min(self.turnover, self.transaction_cost, self.financing_cost) < 0:
            raise ContractValidationError(
                "turnover and portfolio costs must be nonnegative"
            )

        try:
            positions = tuple(self.positions)
        except TypeError as exc:
            raise ContractValidationError(
                "positions must be an ordered collection"
            ) from exc
        if any(
            not isinstance(position, PortfolioPositionResult) for position in positions
        ):
            raise ContractValidationError(
                "positions must contain PortfolioPositionResult values"
            )
        instrument_ids = [position.instrument for position in positions]
        position_ids = [position.position_id for position in positions]
        if len(set(instrument_ids)) != len(instrument_ids):
            raise ContractValidationError("position instruments must be unique")
        if len(set(position_ids)) != len(position_ids):
            raise ContractValidationError("position IDs must be unique")
        object.__setattr__(self, "positions", positions)

        actual_gross = math.fsum(abs(position.actual_weight) for position in positions)
        actual_net = math.fsum(position.actual_weight for position in positions)
        if not _numeric_close(self.gross_exposure, actual_gross):
            raise ContractValidationError(
                "gross_exposure must equal the sum of absolute actual weights"
            )
        if not _numeric_close(self.net_exposure, actual_net):
            raise ContractValidationError(
                "net_exposure must equal signed actual weights"
            )

        short_collateral = self.nav * math.fsum(
            max(0.0, -position.actual_weight) for position in positions
        )
        if not _numeric_close(self.restricted_short_collateral, short_collateral):
            raise ContractValidationError(
                "restricted_short_collateral must equal 100% of short notional"
            )
        signed_positions = self.nav * actual_net
        if not _numeric_close(
            self.nav,
            self.free_cash + self.restricted_short_collateral + signed_positions,
        ):
            raise ContractValidationError(
                "NAV must equal free cash plus collateral plus signed position values"
            )
        for position in positions:
            if position.mark_price is not None and not _numeric_close(
                position.actual_weight,
                position.quantity * position.mark_price / self.nav,
            ):
                raise ContractValidationError(
                    "actual_weight must reconcile with quantity and mark_price"
                )


@dataclass(frozen=True, slots=True)
class PortfolioStrategyResultBatch:
    portfolio_id: str
    strategy_id: str
    currency: str
    results: tuple[PortfolioStrategyResult, ...]
    max_gross_exposure: float = 1.0
    schema_version: int = 1
    assumptions: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        for name in ("portfolio_id", "strategy_id", "currency"):
            _identifier(getattr(self, name), name)
        if self.schema_version != 1:
            raise ContractValidationError("schema_version must be 1")
        _finite(self.max_gross_exposure, "max_gross_exposure")
        if not 0 < self.max_gross_exposure <= 1:
            raise ContractValidationError("max_gross_exposure must be in (0, 1]")
        try:
            results = tuple(self.results)
        except TypeError as exc:
            raise ContractValidationError(
                "results must be an ordered collection"
            ) from exc
        if not results or any(
            not isinstance(result, PortfolioStrategyResult) for result in results
        ):
            raise ContractValidationError(
                "results must contain one or more PortfolioStrategyResult values"
            )
        result_ids = [result.result_id for result in results]
        if len(set(result_ids)) != len(result_ids):
            raise ContractValidationError("portfolio result IDs must be unique")
        if any(
            left.decision_time >= right.decision_time
            for left, right in pairwise(results)
        ):
            raise ContractValidationError(
                "portfolio result decision_time values must be strictly increasing"
            )
        for result in results:
            target_gross = math.fsum(
                abs(position.target_weight) for position in result.positions
            )
            actual_gross = math.fsum(
                abs(position.actual_weight) for position in result.positions
            )
            if target_gross > self.max_gross_exposure + 1e-8:
                raise ContractValidationError(
                    "target gross exposure exceeds max_gross_exposure"
                )
            if actual_gross > self.max_gross_exposure + 1e-8:
                raise ContractValidationError(
                    "actual gross exposure exceeds max_gross_exposure"
                )
        object.__setattr__(self, "results", results)
        if self.assumptions is not None:
            if not isinstance(self.assumptions, Mapping):
                raise ContractValidationError("assumptions must be an object")
            assumptions = dict(self.assumptions)
            _json_value(assumptions, "assumptions")
            object.__setattr__(self, "assumptions", assumptions)


@dataclass(frozen=True, slots=True)
class StrategyOutcome:
    result_id: str
    target_observed_start: date | datetime
    target_observed_end: date | datetime | None
    realized_return: float | None
    label_matured_at: date | datetime | None
    outcome_available_at: date | datetime | None

    def __post_init__(self) -> None:
        _identifier(self.result_id, "result_id")
        _time(self.target_observed_start, "target_observed_start")
        for name in ("target_observed_end", "label_matured_at", "outcome_available_at"):
            _time(getattr(self, name), name, optional=True)
        _finite(self.realized_return, "realized_return", optional=True)
        if self.realized_return is not None and (
            self.target_observed_end is None or self.label_matured_at is None
        ):
            raise ContractValidationError(
                "realized_return requires target_observed_end and label_matured_at"
            )
        if self.target_observed_end is not None and _not_after(
            self.target_observed_end,
            self.target_observed_start,
            "target_observed_start/target_observed_end",
        ):
            raise ContractValidationError(
                "target_observed_end must follow target_observed_start"
            )
        if (
            self.label_matured_at is not None
            and self.target_observed_end is not None
            and not _not_after(
                self.target_observed_end,
                self.label_matured_at,
                "target_observed_end/label_matured_at",
            )
        ):
            raise ContractValidationError(
                "label_matured_at cannot precede target_observed_end"
            )
        if (
            self.outcome_available_at is not None
            and self.label_matured_at is not None
            and not _not_after(
                self.label_matured_at,
                self.outcome_available_at,
                "label_matured_at/outcome_available_at",
            )
        ):
            raise ContractValidationError(
                "outcome_available_at cannot precede label_matured_at"
            )


@dataclass(frozen=True, slots=True)
class StrategyOutcomeBatch:
    outcomes: tuple[StrategyOutcome, ...]

    def __post_init__(self) -> None:
        ids = [item.result_id for item in self.outcomes]
        if len(set(ids)) != len(ids):
            raise ContractValidationError("result_id values must be unique in outcomes")


def validate_strategy_outcome_links(
    results: StrategyResultBatch, outcomes: StrategyOutcomeBatch
) -> None:
    known = {item.result_id for item in results.results}
    for item in outcomes.outcomes:
        if item.result_id not in known:
            raise ContractValidationError(
                f"outcome result_id {item.result_id!r} has no matching StrategyResult"
            )


def to_primitive(value: Any) -> Any:
    """Convert contract values to JSON-compatible primitives, preserving nulls."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, PredictionBatch):
        omitted = (
            frozenset()
            if value.schema_version == 2
            else frozenset(
                {"signal_available_at", "model_revision", "threshold_revision"}
            )
        )
        return {
            "predictions": [
                _dataclass_primitive(item, omitted) for item in value.predictions
            ],
            "selections": [to_primitive(item) for item in value.selections],
            "schema_version": value.schema_version,
        }
    if isinstance(value, Metrics):
        omitted = (
            frozenset()
            if value.schema_version == 2
            else frozenset({"strategy_id", "portfolio_id"})
        )
        serialized = {
            "items": [_dataclass_primitive(item, omitted) for item in value.items],
            "schema_version": value.schema_version,
        }
        if value.schema_version == 2:
            serialized["currency"] = value.currency
        return serialized
    if is_dataclass(value):
        return {
            field.name: to_primitive(getattr(value, field.name))
            for field in fields(value)
        }
    if isinstance(value, Mapping):
        return {str(key): to_primitive(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [to_primitive(item) for item in value]
    raise ContractValidationError(
        f"cannot serialize {type(value).__name__} as a contract value"
    )


def _dataclass_primitive(value: Any, omitted: frozenset[str]) -> dict[str, Any]:
    return {
        field.name: to_primitive(getattr(value, field.name))
        for field in fields(value)
        if field.name not in omitted
    }
