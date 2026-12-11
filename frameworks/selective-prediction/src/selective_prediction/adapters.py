"""Adapters from the existing method outputs to shared decision contracts.

The adapters preserve native method fields in diagnostics and never copy
realized labels or returns into a PredictionBatch.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from .contracts import (
    ContractValidationError,
    MarketData,
    Outcome,
    OutcomeBatch,
    Prediction,
    PredictionBatch,
    ReliabilityEstimate,
    Selection,
    SelectionStatus,
)
from .interfaces import PredictionRequest, SelectivePredictionMethod


def _date(value: Any, field: str, *, optional: bool = False) -> date | None:
    if value is None or pd.isna(value):
        if optional:
            return None
        raise ContractValidationError(f"{field} is required")
    return pd.Timestamp(value).date()


def _number(value: Any) -> float | None:
    if value is None or pd.isna(value):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def _bool(value: Any) -> bool:
    if pd.isna(value):
        return False
    return bool(value)


def _text_or_none(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    return str(value)


def _batch(
    predictions: list[Prediction], selections: list[Selection]
) -> PredictionBatch:
    return PredictionBatch(tuple(predictions), tuple(selections))


def confidence_batch(rows: pd.DataFrame) -> PredictionBatch:
    """Adapt historical confidence decisions, excluding the legacy actual column."""
    predictions, selections = [], []
    for index, row in rows.reset_index(drop=True).iterrows():
        accepted = _bool(row["accepted"])
        decision_time = _date(row["decision_date"], "decision_date")
        training_cutoff = _date(row.get("checkpoint"), "checkpoint")
        prediction_id = f"confidence:{row['instrument']}:{_date(row['decision_date'], 'decision_date')}:{index}"
        score = _number(row.get("confidence"))
        predictions.append(
            Prediction(
                prediction_id=prediction_id,
                instrument=str(row["instrument"]),
                method_id="confidence",
                variant_id="historical",
                decision_time=decision_time,
                information_cutoff=decision_time,
                training_cutoff=training_cutoff,
                target_start=_date(row["target_start"], "target_start"),
                target_end=_date(row.get("target_end"), "target_end", optional=True),
                prediction_type="binary_direction",
                prediction_value=int(row["prediction"]),
                reliability=ReliabilityEstimate(
                    "confidence_score", score, "confidence_score"
                ),
                diagnostics={
                    "class_labels": {"0": "non_up", "1": "up"},
                    "selected_model": str(row["model"]),
                    "threshold": _number(row.get("threshold")),
                },
            )
        )
        selections.append(
            Selection(
                prediction_id,
                SelectionStatus.ACCEPTED if accepted else SelectionStatus.REJECTED,
                "historical_calibration_threshold_met"
                if accepted
                else "below_historical_calibration_threshold",
                {"score": score, "threshold": _number(row.get("threshold"))},
            )
        )
    return _batch(predictions, selections)


def vard_batches(rows: pd.DataFrame, variant: str) -> PredictionBatch:
    """Adapt one VARD A-D defense variant while preserving native uncertainty."""
    if variant not in "ABCD" or len(variant) != 1:
        raise ValueError("variant must be one of A, B, C, or D")
    predictions, selections = [], []
    for index, row in rows.reset_index(drop=True).iterrows():
        estimate = _number(row["prediction"])
        has_candidate = estimate is not None and estimate < 0
        accepted = _bool(row[f"accepted_{variant}"])
        decision = _date(row["decision_date"], "decision_date")
        training_cutoff = _date(row.get("checkpoint"), "checkpoint")
        prediction_id = f"vard:{variant}:{row['instrument']}:{decision}:{index}"
        predictions.append(
            Prediction(
                prediction_id=prediction_id,
                instrument=str(row["instrument"]),
                method_id="vard",
                variant_id=variant,
                decision_time=decision,
                information_cutoff=decision,
                training_cutoff=training_cutoff,
                target_start=_date(row["target_start"], "target_start"),
                target_end=_date(row.get("target_end"), "target_end", optional=True),
                prediction_type="expected_return",
                prediction_value=estimate,
                reliability=ReliabilityEstimate(
                    "aleatoric_variance",
                    _number(row.get("aleatoric")),
                    "return_variance",
                ),
                diagnostics={
                    "epistemic_variance": _number(row.get("epistemic")),
                    "aleatoric_rank": _number(row.get("aleatoric_rank")),
                    "epistemic_rank": _number(row.get("epistemic_rank")),
                    "allocation_defense_variant": variant,
                },
            )
        )
        if not has_candidate:
            status, reason = SelectionStatus.NOT_A_CANDIDATE, "no_defense_candidate"
        elif accepted:
            status, reason = (
                SelectionStatus.ACCEPTED,
                f"vard_{variant}_defense_selected",
            )
        else:
            status, reason = SelectionStatus.REJECTED, f"vard_{variant}_filter_rejected"
        selections.append(
            Selection(
                prediction_id,
                status,
                reason,
                {
                    "aleatoric_rank": _number(row.get("aleatoric_rank")),
                    "epistemic_rank": _number(row.get("epistemic_rank")),
                },
            )
        )
    return _batch(predictions, selections)


def shmm_batch(rows: pd.DataFrame) -> PredictionBatch:
    """Adapt all selected sHMM method variants from a legacy result frame."""
    predictions, selections = [], []
    for index, row in rows.reset_index(drop=True).iterrows():
        method_id = str(row["method"])
        value = _number(row.get("prediction"))
        accepted = _bool(row.get("accepted"))
        reason = row.get("abstention_reason")
        status = (
            SelectionStatus.ABSTAINED
            if value is None
            else SelectionStatus.ACCEPTED
            if accepted
            else SelectionStatus.REJECTED
        )
        prediction_id = (
            f"shmm:{method_id}:{row['instrument']}:"
            f"{_date(row['decision_date'], 'decision_date')}:{index}"
        )
        reliability_value = _number(row.get("posterior_confidence"))
        reliability_name, reliability_unit = (
            "state_posterior_probability",
            "posterior_probability",
        )
        if reliability_value is None:
            reliability_value = _number(row.get("confidence"))
            reliability_name, reliability_unit = (
                "ambiguity_confidence",
                "normalized_log_likelihood_margin",
            )
        predictions.append(
            Prediction(
                prediction_id=prediction_id,
                instrument=str(row["instrument"]),
                method_id=f"shmm.{method_id}",
                variant_id=method_id,
                decision_time=_date(row["decision_date"], "decision_date"),
                information_cutoff=_date(
                    row["information_cutoff"], "information_cutoff"
                ),
                training_cutoff=_date(row.get("training_cutoff"), "training_cutoff"),
                target_start=_date(row["target_start"], "target_start"),
                target_end=_date(row["target_end"], "target_end", optional=True),
                prediction_type="binary_direction",
                prediction_value=value,
                reliability=ReliabilityEstimate(
                    reliability_name, reliability_value, reliability_unit
                )
                if reliability_value is not None
                else None,
                diagnostics={
                    "method_label": str(row.get("method_label", method_id)),
                    "class_labels": {"0": "down", "1": "up"},
                    "state_path": _text_or_none(row.get("state_path")),
                    "state_visit_rate": _number(row.get("state_visit_rate")),
                    "state_risk": _number(row.get("state_risk")),
                    "posterior_confidence": _number(row.get("posterior_confidence")),
                    "confidence": _number(row.get("confidence")),
                    "threshold": _number(row.get("threshold")),
                    "log_likelihood_difference": _number(
                        row.get("log_likelihood_difference")
                    ),
                    "expected_rejection_probability": _number(
                        row.get("expected_rejection_probability")
                    ),
                    "training_expected_rejection_rate": _number(
                        row.get("training_expected_rejection_rate")
                    ),
                    "randomized_reject_probability": _number(
                        row.get("randomized_reject_probability")
                    ),
                    "rejection_bound": _number(row.get("rejection_bound")),
                },
            )
        )
        selections.append(
            Selection(
                prediction_id,
                status,
                str(reason)
                if isinstance(reason, str) and reason
                else "accepted_by_method"
                if status is SelectionStatus.ACCEPTED
                else "rejected_by_method"
                if status is SelectionStatus.REJECTED
                else "method_abstained",
                {
                    "expected_rejection_probability": _number(
                        row.get("expected_rejection_probability")
                    )
                },
            )
        )
    return _batch(predictions, selections)


def filter_available_market_data(
    market_data: MarketData, *, cutoff: date | datetime
) -> MarketData:
    """Exclude observations whose known available_at follows cutoff without fabricating PIT."""
    cutoff_day = cutoff.date() if isinstance(cutoff, datetime) else cutoff
    kept = []
    for obs in market_data.observations:
        if obs.available_at is not None:
            available_day = (
                obs.available_at.date()
                if isinstance(obs.available_at, datetime)
                else obs.available_at
            )
            if available_day > cutoff_day:
                continue
        kept.append(obs)
    if not kept:
        raise ContractValidationError("no observations available by cutoff")
    return replace(market_data, observations=tuple(kept))


def _series(data: MarketData) -> pd.Series:
    return pd.Series(
        [item.price for item in data.observations],
        index=pd.DatetimeIndex([item.session_date for item in data.observations]),
        dtype=float,
    )


class ConfidenceMethod(SelectivePredictionMethod):
    def run(self, request: PredictionRequest) -> PredictionBatch:
        from .confidence import confidence

        start, end = request.settings["start"], request.settings["end"]
        data = request.market_data
        if "information_cutoff" in request.settings:
            data = filter_available_market_data(
                data, cutoff=request.settings["information_cutoff"]
            )
        rows = confidence(
            _series(data),
            request.instrument,
            str(start),
            str(end),
            seed=int(request.settings.get("seed", 42)),
            quantile=float(request.settings.get("quantile", 0.9)),
        )
        return confidence_batch(rows)


class VardMethod(SelectivePredictionMethod):
    def run(self, request: PredictionRequest) -> PredictionBatch:
        from .vard import VardSettings, vard

        start, end = request.settings["start"], request.settings["end"]
        data = request.market_data
        if "information_cutoff" in request.settings:
            data = filter_available_market_data(
                data, cutoff=request.settings["information_cutoff"]
            )
        settings = request.settings.get("vard_settings", VardSettings())
        rows = vard(
            _series(data),
            request.instrument,
            str(start),
            str(end),
            settings,
        )
        batches = [vard_batches(rows, variant) for variant in "ABCD"]
        return _batch(
            [item for batch in batches for item in batch.predictions],
            [item for batch in batches for item in batch.selections],
        )


class ShmmMethod(SelectivePredictionMethod):
    def run(self, request: PredictionRequest) -> PredictionBatch:
        from .shmm import ShmmSettings, shmm

        start, end = request.settings["start"], request.settings["end"]
        data = request.market_data
        if "information_cutoff" in request.settings:
            data = filter_available_market_data(
                data, cutoff=request.settings["information_cutoff"]
            )
        settings = request.settings.get("shmm_settings", ShmmSettings())
        rows = shmm(
            _series(data),
            request.instrument,
            str(start),
            str(end),
            settings,
        )
        return shmm_batch(rows)


class TwoStageMethod(SelectivePredictionMethod):
    """Optional Two-Stage runner adapter; imports its extra only on execution."""

    def run(self, request: PredictionRequest) -> PredictionBatch:
        from .two_stage_runner import run_two_stage

        settings = request.settings
        data = request.market_data
        if "information_cutoff" in settings:
            data = filter_available_market_data(
                data, cutoff=settings["information_cutoff"]
            )
        output = Path(settings["output_dir"])
        if settings.get("isolate_instrument_output"):
            output = output / request.instrument
        run_two_stage(
            _series(data),
            dict(settings.get("provenance", {})),
            request.instrument,
            dict(settings["config"]),
            output,
            config_sha256=settings.get("config_sha256"),
            device=str(settings.get("device", "cpu")),
            command=settings.get("command"),
        )
        return two_stage_batch(pd.read_csv(output / "predictions.csv"))


def two_stage_batch(rows: pd.DataFrame) -> PredictionBatch:
    predictions, selections = [], []
    for index, row in rows.reset_index(drop=True).iterrows():
        direction = int(row["primary_direction"])
        accepted = _bool(row["accepted"])
        reason = row.get("abstention_reason")
        if accepted:
            status = SelectionStatus.ACCEPTED
        elif direction == 0 or (
            isinstance(reason, str)
            and reason
            in {
                "no_feasible_validation_threshold",
                "insufficient_training_samples",
                "insufficient_model_validation_samples",
                "insufficient_threshold_validation_samples",
                "m2_model_unavailable",
            }
        ):
            status = SelectionStatus.ABSTAINED
        else:
            status = SelectionStatus.REJECTED
        decision = _date(row["decision_date"], "decision_date")
        variant = str(row["variant"])
        prediction_id = f"two-stage:{variant}:{row['instrument']}:{decision}:{index}"
        score = _number(row.get("reliability_score"))
        predictions.append(
            Prediction(
                prediction_id,
                str(row["instrument"]),
                "chronos_two_stage",
                variant,
                decision,
                decision,
                None,
                _date(row["target_start_date"], "target_start_date"),
                _date(row["target_end_date"], "target_end_date", optional=True),
                "direction",
                direction if direction else None,
                ReliabilityEstimate("m2_reliability_score", score, "model_score")
                if score is not None
                else None,
                {
                    "p_up": _number(row.get("p_up")),
                    "p_down": _number(row.get("p_down")),
                    "primary_direction": direction,
                    "reliability_threshold": _number(row.get("reliability_threshold")),
                },
            )
        )
        selections.append(
            Selection(
                prediction_id,
                status,
                str(reason)
                if isinstance(reason, str) and reason
                else "m2_reliability_threshold_met"
                if accepted
                else "m2_signal_rejected"
                if direction
                else "m1_no_directional_signal",
            )
        )
    return _batch(predictions, selections)


def mature_outcomes(
    batch: PredictionBatch,
    realized: Mapping[str, Mapping[str, Any]],
    *,
    available_at: Mapping[str, date] | None = None,
) -> OutcomeBatch:
    """Build a separate outcome batch from an explicit, keyed source mapping."""
    outcomes = []
    available_at = available_at or {}
    for prediction_id, item in realized.items():
        outcomes.append(Outcome(prediction_id=prediction_id, **item))
    result = OutcomeBatch(tuple(outcomes))
    from .contracts import validate_outcome_links

    validate_outcome_links(batch, result)
    return result
