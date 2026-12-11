"""Validated, method-neutral contracts for selective prediction.

Decision records deliberately contain no realized outcome fields. Outcomes are
joined separately after their labels have matured.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass
from datetime import date, datetime
from enum import Enum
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

    def __post_init__(self) -> None:
        for name in (
            "prediction_id",
            "instrument",
            "method_id",
            "variant_id",
            "prediction_type",
        ):
            _identifier(getattr(self, name), name)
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
        if self.schema_version != 1:
            raise ContractValidationError("schema_version must be 1")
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


@dataclass(frozen=True, slots=True)
class Metric:
    name: str
    value: float | None
    numerator: float | int | None = None
    denominator: float | int | None = None
    denominator_definition: str | None = None
    method_id: str | None = None
    variant_id: str | None = None
    strategy_id: str | None = None
    portfolio_id: str | None = None
    cohort_id: str | None = None
    window_id: str | None = None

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
            "strategy_id",
            "portfolio_id",
            "cohort_id",
            "window_id",
        ):
            value = getattr(self, name)
            if value is not None:
                _identifier(value, name)


@dataclass(frozen=True, slots=True)
class Metrics:
    items: tuple[Metric, ...]
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ContractValidationError("schema_version must be 1")
        keys = [
            (
                item.name,
                item.method_id,
                item.variant_id,
                item.strategy_id,
                item.portfolio_id,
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


@dataclass(frozen=True, slots=True)
class PortfolioResult:
    result_id: str
    portfolio_id: str
    strategy_id: str
    decision_time: date | datetime
    target_end: date | datetime
    target_weights: Mapping[str, float]
    gross_exposure: float
    net_exposure: float
    turnover: float
    transaction_cost: float
    actual_weights: Mapping[str, float] | None = None
    max_gross_exposure: float | None = None
    cash_value: float | None = None
    total_value: float | None = None
    realized_return: float | None = None
    currency: str | None = None
    diagnostics: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        for name in ("result_id", "portfolio_id", "strategy_id"):
            _identifier(getattr(self, name), name)
        for name in ("decision_time", "target_end"):
            _time(getattr(self, name), name)
        if not _not_after(
            self.decision_time, self.target_end, "decision_time/target_end"
        ):
            raise ContractValidationError("target_end must not precede decision_time")
        if not isinstance(self.target_weights, Mapping) or not self.target_weights:
            raise ContractValidationError("target_weights must be a nonempty mapping")
        for sym, weight in self.target_weights.items():
            _identifier(sym, "target_weights key")
            _finite(weight, f"target_weights[{sym}]")
        if self.actual_weights is not None:
            if not isinstance(self.actual_weights, Mapping):
                raise ContractValidationError("actual_weights must be a mapping")
            for sym, weight in self.actual_weights.items():
                _identifier(sym, "actual_weights key")
                _finite(weight, f"actual_weights[{sym}]")
        for name in (
            "gross_exposure",
            "net_exposure",
            "turnover",
            "transaction_cost",
            "max_gross_exposure",
            "cash_value",
            "total_value",
            "realized_return",
        ):
            _finite(getattr(self, name), name, optional=True)
        if self.gross_exposure < 0 or self.turnover < 0 or self.transaction_cost < 0:
            raise ContractValidationError(
                "gross_exposure, turnover, and transaction_cost must be nonnegative"
            )
        if (
            self.max_gross_exposure is not None
            and self.gross_exposure > self.max_gross_exposure + 1e-12
        ):
            raise ContractValidationError(
                "gross_exposure exceeds max_gross_exposure"
            )
        if self.currency is not None:
            _identifier(self.currency, "currency")
        if self.diagnostics is None:
            object.__setattr__(self, "diagnostics", {})
        if not isinstance(self.diagnostics, Mapping):
            raise ContractValidationError("diagnostics must be an object")
        _json_value(self.diagnostics, "diagnostics")


@dataclass(frozen=True, slots=True)
class PortfolioResultBatch:
    results: tuple[PortfolioResult, ...]
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ContractValidationError("schema_version must be 1")
        ids = [item.result_id for item in self.results]
        if len(set(ids)) != len(ids):
            raise ContractValidationError("result_id values must be unique")


@dataclass(frozen=True, slots=True)
class PortfolioOutcome:
    result_id: str
    target_observed_start: date | datetime
    target_observed_end: date | datetime | None
    instrument_returns: Mapping[str, float]
    label_matured_at: date | datetime | None
    outcome_available_at: date | datetime | None = None

    def __post_init__(self) -> None:
        _identifier(self.result_id, "result_id")
        _time(self.target_observed_start, "target_observed_start")
        for name in ("target_observed_end", "label_matured_at", "outcome_available_at"):
            _time(getattr(self, name), name, optional=True)
        if not isinstance(self.instrument_returns, Mapping):
            raise ContractValidationError("instrument_returns must be a mapping")
        for sym, ret in self.instrument_returns.items():
            _identifier(sym, "instrument_returns key")
            _finite(ret, f"instrument_returns[{sym}]")
        if self.instrument_returns and (
            self.target_observed_end is None or self.label_matured_at is None
        ):
            raise ContractValidationError(
                "instrument_returns requires target_observed_end and label_matured_at"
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
class PortfolioOutcomeBatch:
    outcomes: tuple[PortfolioOutcome, ...]

    def __post_init__(self) -> None:
        ids = [item.result_id for item in self.outcomes]
        if len(set(ids)) != len(ids):
            raise ContractValidationError("result_id values must be unique in outcomes")


def validate_portfolio_outcome_links(
    results: PortfolioResultBatch, outcomes: PortfolioOutcomeBatch
) -> None:
    known = {item.result_id for item in results.results}
    for item in outcomes.outcomes:
        if item.result_id not in known:
            raise ContractValidationError(
                f"outcome result_id {item.result_id!r} has no matching PortfolioResult"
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
