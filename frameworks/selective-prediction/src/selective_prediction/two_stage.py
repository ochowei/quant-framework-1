"""Chronos two-stage timing, calibration and reporting contracts."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import roc_curve

DEFAULT_SPLIT = {
    "primary_train": 0.50,
    "primary_validation": 0.10,
    "meta_train": 0.70,
    "meta_validation": 0.15,
}
RELIABILITY_VARIANTS = ("baseline", "revin", "revin_learned_pe")


@dataclass(frozen=True)
class TwoStageWindows:
    """Past-only features and forward labels with explicit information times."""

    observation_dates: pd.DatetimeIndex
    observation_window_start_dates: pd.DatetimeIndex
    observation_window_end_dates: pd.DatetimeIndex
    decision_dates: pd.DatetimeIndex
    target_start_dates: pd.DatetimeIndex
    target_end_dates: pd.DatetimeIndex
    label_maturity_dates: pd.DatetimeIndex
    decision_indices: np.ndarray
    target_indices: np.ndarray
    windows: np.ndarray
    start_prices: np.ndarray
    future_prices: np.ndarray
    returns: np.ndarray
    labels: np.ndarray


def build_windows(
    prices: pd.Series,
    lookback: int = 90,
    horizon: int = 7,
    movement_threshold: float = 0.002,
) -> TwoStageWindows:
    """Build 90-session features ending at each decision and a forward target."""
    if lookback < 1 or horizon < 1:
        raise ValueError("lookback and horizon must be positive")
    if not np.isfinite(movement_threshold) or movement_threshold < 0:
        raise ValueError("movement_threshold must be finite and nonnegative")
    if not isinstance(prices, pd.Series) or prices.empty:
        raise ValueError("prices must be a nonempty Series")
    if not prices.index.is_monotonic_increasing or prices.index.has_duplicates:
        raise ValueError("prices must have unique ascending observation dates")
    values = pd.to_numeric(prices, errors="coerce").to_numpy(dtype=np.float64)
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("prices must be finite and positive")
    stop = len(values) - horizon
    if stop < lookback:
        raise ValueError(
            f"Need at least {lookback + horizon} observations; got {len(values)}"
        )
    decision_indices = np.arange(lookback - 1, stop, dtype=np.int64)
    target_indices = decision_indices + horizon
    dates = pd.DatetimeIndex(prices.index)
    windows = np.stack(
        [values[index - lookback + 1 : index + 1] for index in decision_indices]
    ).astype(np.float32)
    start_prices = values[decision_indices]
    future_prices = values[target_indices]
    returns = future_prices / start_prices - 1.0
    labels = np.where(
        returns > movement_threshold,
        1,
        np.where(returns < -movement_threshold, -1, 0),
    ).astype(np.int8)
    decision_dates = dates.take(decision_indices)
    target_end_dates = dates.take(target_indices)
    return TwoStageWindows(
        observation_dates=dates,
        observation_window_start_dates=dates.take(decision_indices - lookback + 1),
        observation_window_end_dates=dates.take(decision_indices),
        decision_dates=decision_dates,
        target_start_dates=decision_dates,
        target_end_dates=target_end_dates,
        label_maturity_dates=target_end_dates,
        decision_indices=decision_indices,
        target_indices=target_indices,
        windows=windows,
        start_prices=start_prices,
        future_prices=future_prices,
        returns=returns,
        labels=labels,
    )


@dataclass(frozen=True)
class TwoStageDecisionWindows:
    """Decision-only rolling windows that do not require future target labels."""

    observation_dates: pd.DatetimeIndex
    observation_window_start_dates: pd.DatetimeIndex
    observation_window_end_dates: pd.DatetimeIndex
    decision_dates: pd.DatetimeIndex
    target_start_dates: pd.DatetimeIndex
    target_end_dates: pd.DatetimeIndex
    decision_indices: np.ndarray
    windows: np.ndarray
    start_prices: np.ndarray


def build_decision_windows(
    prices: pd.Series,
    lookback: int = 90,
    horizon: int = 7,
) -> TwoStageDecisionWindows:
    """Build past-only decision windows through the latest observed session."""
    if lookback < 1 or horizon < 1:
        raise ValueError("lookback and horizon must be positive")
    if not isinstance(prices, pd.Series) or prices.empty:
        raise ValueError("prices must be a nonempty Series")
    if not prices.index.is_monotonic_increasing or prices.index.has_duplicates:
        raise ValueError("prices must have unique ascending observation dates")
    values = pd.to_numeric(prices, errors="coerce").to_numpy(dtype=np.float64)
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("prices must be finite and positive")
    if len(values) < lookback:
        raise ValueError(f"Need at least {lookback} observations; got {len(values)}")
    decision_indices = np.arange(lookback - 1, len(values), dtype=np.int64)
    dates = pd.DatetimeIndex(prices.index)
    windows = np.stack(
        [values[index - lookback + 1 : index + 1] for index in decision_indices]
    ).astype(np.float32)
    start_prices = values[decision_indices]
    decision_dates = dates.take(decision_indices)
    target_end_list = [
        dates[index + horizon] if index + horizon < len(values) else pd.NaT
        for index in decision_indices
    ]
    return TwoStageDecisionWindows(
        observation_dates=dates,
        observation_window_start_dates=dates.take(decision_indices - lookback + 1),
        observation_window_end_dates=dates.take(decision_indices),
        decision_dates=decision_dates,
        target_start_dates=decision_dates,
        target_end_dates=pd.DatetimeIndex(target_end_list),
        decision_indices=decision_indices,
        windows=windows,
        start_prices=start_prices,
    )


def build_split_plan(
    observation_count: int,
    decision_indices: np.ndarray,
    target_indices: np.ndarray,
    split_config: dict[str, float] | None = None,
    *,
    split_dates: dict[str, str] | None = None,
    observation_dates: pd.DatetimeIndex | None = None,
) -> dict[str, dict[str, Any]]:
    """Build fixed chronological stages and purge labels at every boundary.

    The M2 validation span is split into an early-stopping block and a distinct
    operating-threshold calibration block. Historical feature windows may use
    earlier observations; each window itself still ends at its decision time.
    """
    if observation_count < 1:
        raise ValueError("observation_count must be positive")
    decisions = np.asarray(decision_indices, dtype=np.int64)
    targets = np.asarray(target_indices, dtype=np.int64)
    if decisions.ndim != 1 or targets.ndim != 1 or len(decisions) != len(targets):
        raise ValueError("decision_indices and target_indices must be aligned vectors")
    if np.any(decisions < 0) or np.any(targets <= decisions):
        raise ValueError("target indices must follow valid decision indices")
    if np.any(targets >= observation_count):
        raise ValueError("target indices must be within the observed price series")

    if split_dates is not None:
        if observation_dates is None or len(observation_dates) != observation_count:
            raise ValueError(
                "observation_dates aligned with observation_count is required for split_dates"
            )
        required_keys = (
            "m1_training_end",
            "m1_validation_end",
            "m2_training_end",
            "m2_model_validation_end",
            "m2_threshold_validation_end",
        )
        missing = [key for key in required_keys if key not in split_dates]
        if missing:
            raise ValueError(f"split_dates missing required boundaries: {missing}")
        dates = pd.DatetimeIndex(observation_dates)
        resolved = [
            int(dates.searchsorted(pd.Timestamp(split_dates[key]), side="left"))
            for key in required_keys
        ]
        (
            m1_training_end,
            m1_validation_end,
            m2_training_end,
            m2_model_validation_end,
            m2_threshold_validation_end,
        ) = resolved
        if not (
            0
            < m1_training_end
            < m1_validation_end
            < m2_training_end
            <= m2_model_validation_end
            < m2_threshold_validation_end
            < observation_count
        ):
            raise ValueError(
                "split_dates must define strictly ordered nonempty chronological stages"
            )
    else:
        fractions = {**DEFAULT_SPLIT, **(split_config or {})}
        primary_train = float(fractions["primary_train"])
        primary_validation = float(fractions["primary_validation"])
        meta_train = float(fractions["meta_train"])
        meta_validation = float(fractions["meta_validation"])
        if (
            not 0 < primary_train < 1
            or not 0 < primary_validation < 1
            or primary_train + primary_validation >= 1
            or not 0 < meta_train < 1
            or not 0 < meta_validation < 1
            or meta_train + meta_validation >= 1
        ):
            raise ValueError(
                "split fractions must define ordered nonempty chronological stages"
            )

        m1_training_end = int(observation_count * primary_train)
        m1_validation_end = int(
            observation_count * (primary_train + primary_validation)
        )
        remaining = observation_count - m1_validation_end
        m2_training_end = m1_validation_end + int(remaining * meta_train)
        m2_threshold_validation_end = m1_validation_end + int(
            remaining * (meta_train + meta_validation)
        )
        m2_model_validation_end = (
            m2_training_end + (m2_threshold_validation_end - m2_training_end) // 2
        )
    boundaries = {
        "m1_training_end": m1_training_end,
        "m1_validation_end": m1_validation_end,
        "m2_training_end": m2_training_end,
        "m2_model_validation_end": m2_model_validation_end,
        "m2_threshold_validation_end": m2_threshold_validation_end,
        "final_test_end": observation_count,
    }
    intervals = {
        "m1_training": (0, m1_training_end, "m1_training_end"),
        "m1_validation": (
            m1_training_end,
            m1_validation_end,
            "m1_validation_end",
        ),
        "m2_training": (
            m1_validation_end,
            m2_training_end,
            "m2_training_end",
        ),
        "m2_model_validation": (
            m2_training_end,
            m2_model_validation_end,
            "m2_model_validation_end",
        ),
        "m2_threshold_validation": (
            m2_model_validation_end,
            m2_threshold_validation_end,
            "m2_threshold_validation_end",
        ),
        "final_test": (
            m2_threshold_validation_end,
            observation_count,
            "final_test_end",
        ),
    }
    indices: dict[str, np.ndarray] = {}
    for name, (start, end, maturity_boundary) in intervals.items():
        in_decision_stage = (decisions >= start) & (decisions < end)
        labels_mature_before_next_stage = targets < boundaries[maturity_boundary]
        indices[name] = np.flatnonzero(
            in_decision_stage & labels_mature_before_next_stage
        )
    return {"boundaries": boundaries, "indices": indices}


def _direction_threshold(
    probability: np.ndarray, truth: np.ndarray, side: int
) -> float:
    positive = np.asarray(truth) == side
    if len(positive) == 0 or positive.all() or not positive.any():
        return 1.0
    fpr, tpr, thresholds = roc_curve(positive.astype(np.uint8), probability)
    valid = np.isfinite(thresholds)
    if not valid.any():
        return 1.0
    scores = tpr[valid] - fpr[valid]
    return float(thresholds[valid][int(np.argmax(scores))])


def calibrate_direction_thresholds(
    p_up: np.ndarray, p_down: np.ndarray, truth: np.ndarray
) -> dict[str, float]:
    """Calibrate side-specific Youden thresholds on M1 validation only."""
    up = np.asarray(p_up, dtype=np.float64)
    down = np.asarray(p_down, dtype=np.float64)
    labels = np.asarray(truth, dtype=np.int8)
    if up.ndim != 1 or down.ndim != 1 or labels.ndim != 1:
        raise ValueError("M1 validation values must be vectors")
    if len(up) == 0 or len(up) != len(down) or len(up) != len(labels):
        raise ValueError(
            "M1 probabilities and validation labels must be nonempty and aligned"
        )
    if not np.isfinite(up).all() or not np.isfinite(down).all():
        raise ValueError("M1 probabilities must be finite")
    if (up < 0).any() or (up > 1).any() or (down < 0).any() or (down > 1).any():
        raise ValueError("M1 probabilities must be between zero and one")
    return {
        "tau_up": _direction_threshold(up, labels, 1),
        "tau_down": _direction_threshold(down, labels, -1),
    }


def classify_directions(
    p_up: np.ndarray,
    p_down: np.ndarray,
    tau_up: float,
    tau_down: float,
) -> np.ndarray:
    up = np.asarray(p_up, dtype=np.float64)
    down = np.asarray(p_down, dtype=np.float64)
    if up.shape != down.shape or up.ndim != 1:
        raise ValueError("Up and Down probabilities must be aligned vectors")
    up_selected = up >= tau_up
    down_selected = down >= tau_down
    prediction = np.zeros(len(up), dtype=np.int8)
    prediction[up_selected & ~down_selected] = 1
    prediction[down_selected & ~up_selected] = -1
    both = up_selected & down_selected
    prediction[both & (up >= down)] = 1
    prediction[both & (up < down)] = -1
    return prediction


def reliability_targets(
    primary_prediction: np.ndarray, truth: np.ndarray
) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """Return direction masks and M1 correctness labels for each M2 model."""
    prediction = np.asarray(primary_prediction, dtype=np.int8)
    labels = np.asarray(truth, dtype=np.int8)
    if prediction.shape != labels.shape or prediction.ndim != 1:
        raise ValueError("M1 predictions and labels must be aligned vectors")
    result = {}
    for side in (1, -1):
        mask = prediction == side
        result[side] = (mask, prediction[mask] == labels[mask])
    return result


def supported_reliability_variants() -> tuple[str, ...]:
    return RELIABILITY_VARIANTS


def select_reliability_threshold(
    scores: np.ndarray,
    correct: np.ndarray,
    risk_cap: float = 0.20,
    minimum_coverage: float = 0.05,
) -> dict[str, float | int | bool | None]:
    """Choose maximum feasible validation coverage, or return an abstaining point."""
    confidence = np.asarray(scores, dtype=np.float64)
    labels = np.asarray(correct, dtype=bool)
    if confidence.ndim != 1 or labels.ndim != 1 or len(confidence) != len(labels):
        raise ValueError("reliability scores and labels must be aligned vectors")
    if not 0 <= risk_cap <= 1 or not 0 <= minimum_coverage <= 1:
        raise ValueError("risk and coverage limits must be between zero and one")
    if (
        not np.isfinite(confidence).all()
        or (confidence < 0).any()
        or (confidence > 1).any()
    ):
        raise ValueError("reliability scores must be finite probabilities")
    empty = {
        "threshold": None,
        "validation_coverage": 0.0,
        "validation_risk": None,
        "validation_denominator": len(confidence),
        "validation_accepted": 0,
        "feasible": False,
    }
    if len(confidence) == 0:
        return empty
    candidates = np.unique(np.r_[0.0, confidence, 1.0])
    feasible = []
    for threshold in candidates:
        selected = confidence >= threshold
        accepted = int(selected.sum())
        if accepted == 0:
            continue
        coverage = accepted / len(confidence)
        risk = float(1.0 - labels[selected].mean())
        if coverage >= minimum_coverage and risk <= risk_cap:
            feasible.append((coverage, float(threshold), risk, accepted))
    if not feasible:
        return empty
    coverage, threshold, risk, accepted = max(
        feasible, key=lambda item: (item[0], item[1])
    )
    return {
        "threshold": threshold,
        "validation_coverage": float(coverage),
        "validation_risk": risk,
        "validation_denominator": len(confidence),
        "validation_accepted": accepted,
        "feasible": True,
    }


def apply_reliability_threshold(
    scores: np.ndarray,
    operating_point: dict[str, float | int | bool | None],
) -> np.ndarray:
    confidence = np.asarray(scores, dtype=np.float64)
    threshold = operating_point.get("threshold")
    if not operating_point.get("feasible") or threshold is None:
        return np.zeros(len(confidence), dtype=bool)
    return np.isfinite(confidence) & (confidence >= float(threshold))


def selection_metrics(
    primary_prediction: np.ndarray,
    truth: np.ndarray,
    accepted: np.ndarray,
    reliability_scores: np.ndarray | None = None,
) -> dict[str, int | float | None]:
    prediction = np.asarray(primary_prediction, dtype=np.int8)
    labels = np.asarray(truth, dtype=np.int8)
    gate = np.asarray(accepted, dtype=bool)
    if (
        prediction.ndim != 1
        or labels.shape != prediction.shape
        or gate.shape != prediction.shape
    ):
        raise ValueError("predictions, labels and acceptance must be aligned vectors")
    eligible = prediction != 0
    selected = eligible & gate
    directional = int(eligible.sum())
    accepted_count = int(selected.sum())
    errors = prediction[selected] != labels[selected]
    result: dict[str, int | float | None] = {
        "valid_prediction_denominator": len(prediction),
        "m1_directional_signals": directional,
        "m1_coverage": directional / len(prediction) if len(prediction) else None,
        "m2_coverage_denominator": directional,
        "accepted": accepted_count,
        "rejected_m1_signals": directional - accepted_count,
        "m2_coverage": accepted_count / directional if directional else None,
        "selective_risk": float(errors.mean()) if accepted_count else None,
    }
    if reliability_scores is None:
        result["mean_reliability"] = None
    else:
        scores = np.asarray(reliability_scores, dtype=np.float64)
        if scores.shape != prediction.shape:
            raise ValueError("reliability scores must align with predictions")
        valid = eligible & np.isfinite(scores)
        result["mean_reliability"] = (
            float(scores[valid].mean()) if valid.any() else None
        )
    return result


def prediction_record(
    *,
    instrument: str,
    observation_window_start_date: str | None = None,
    observation_window_end_date: str | None = None,
    decision_date: str,
    target_start_date: str,
    target_end_date: str,
    variant: str,
    p_up: float,
    p_down: float,
    primary_direction: int,
    reliability_score: float | None,
    accepted: bool,
    abstention_reason: str | None,
    reliability_threshold: float | None = None,
) -> dict[str, Any]:
    return {
        "instrument": instrument,
        "observation_window_start_date": observation_window_start_date,
        "observation_window_end_date": observation_window_end_date,
        "decision_date": decision_date,
        "target_start_date": target_start_date,
        "target_end_date": target_end_date,
        "label_maturity_date": target_end_date,
        "method": "two-stage",
        "variant": variant,
        "p_up": float(p_up),
        "p_down": float(p_down),
        "primary_direction": int(primary_direction),
        "reliability_score": (
            None if reliability_score is None else float(reliability_score)
        ),
        "reliability_threshold": (
            None if reliability_threshold is None else float(reliability_threshold)
        ),
        "accepted": bool(accepted),
        "abstention_reason": abstention_reason,
    }


def resolve_primary_source(config: dict[str, Any]) -> dict[str, Any]:
    """Resolve a pinned public checkpoint or an explicitly approved fine-tune."""
    model_id = config.get("model_id")
    revision = config.get("revision")
    samples = int(config.get("samples", 0))
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError("Chronos model_id must be provided")
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", revision):
        raise ValueError("Chronos revision must be a pinned 40-character commit SHA")
    approved = config.get("approved_checkpoint")
    if approved is None:
        if samples < 1:
            raise ValueError("Chronos samples must be positive")
        if model_id == "amazon/chronos-t5-large":
            raise ValueError(
                "The paper's fine-tuned Large model requires an approved checkpoint block"
            )
        return {
            "kind": "public_pretrained",
            "model_id": model_id,
            "revision": revision,
            "samples": samples,
            "fine_tuned": False,
        }
    if not isinstance(approved, dict):
        raise TypeError("approved_checkpoint must be a mapping")
    checkpoint_id = approved.get("model_id")
    checkpoint_revision = approved.get("revision")
    approval_reference = approved.get("approval_reference")
    base_model_id = approved.get("base_model_id")
    if not all(
        isinstance(value, str) and value.strip()
        for value in (
            checkpoint_id,
            checkpoint_revision,
            approval_reference,
            base_model_id,
        )
    ):
        raise ValueError(
            "approved_checkpoint requires an approval reference, model_id, revision and base_model_id"
        )
    if samples < 1:
        raise ValueError("Chronos samples must be positive")
    if base_model_id != model_id:
        raise ValueError(
            "approved checkpoint base_model_id must match the configured Chronos model"
        )
    if checkpoint_id == model_id and checkpoint_revision == revision:
        raise ValueError(
            "approved checkpoint cannot silently reuse the public checkpoint"
        )
    local_checkpoint = Path(checkpoint_id)
    checkpoint_sha256 = approved.get("sha256")
    if local_checkpoint.exists():
        if checkpoint_revision != "local" or not checkpoint_sha256:
            raise ValueError("local checkpoint requires revision 'local' and a sha256")
        actual_sha256 = checkpoint_tree_sha256(local_checkpoint)
        if actual_sha256 != str(checkpoint_sha256).lower():
            raise ValueError("local checkpoint sha256 mismatch")
    elif not re.fullmatch(r"[0-9a-fA-F]{40}", checkpoint_revision):
        raise ValueError(
            "hub checkpoint revision must be a pinned 40-character commit SHA"
        )
    is_local_checkpoint = local_checkpoint.exists()
    result = {
        "kind": "approved_fine_tuned",
        "model_id": (
            "approved-local-checkpoint" if is_local_checkpoint else checkpoint_id
        ),
        "revision": checkpoint_revision,
        "samples": samples,
        "fine_tuned": True,
        "base_model_id": base_model_id,
        "approval_reference_present": True,
        "load_target": (
            str(local_checkpoint.resolve()) if is_local_checkpoint else checkpoint_id
        ),
    }
    if checkpoint_sha256:
        if (
            not isinstance(checkpoint_sha256, str)
            or len(checkpoint_sha256) != 64
            or any(char not in "0123456789abcdef" for char in checkpoint_sha256.lower())
        ):
            raise ValueError(
                "approved checkpoint sha256 must be a 64-character hex digest"
            )
        result["sha256"] = checkpoint_sha256.lower()
    return result


def checkpoint_tree_sha256(path: str | Path) -> str:
    """Hash a local checkpoint file or a path-sorted checkpoint directory."""
    root = Path(path)
    if root.is_file():
        return hashlib.sha256(root.read_bytes()).hexdigest()
    if not root.is_dir():
        raise ValueError("local checkpoint path does not exist")
    members = []
    for member in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = member.relative_to(root).as_posix()
        members.append(
            {
                "path": relative,
                "sha256": hashlib.sha256(member.read_bytes()).hexdigest(),
            }
        )
    if not members:
        raise ValueError("local checkpoint directory is empty")
    payload = json.dumps(
        members, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
