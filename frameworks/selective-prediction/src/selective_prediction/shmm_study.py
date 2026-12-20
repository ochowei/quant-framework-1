"""Research 04 B2 — Shared-fit sHMM study, H04/H05 diagnostics, controls, and bootstrap."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import platform
import sys
from math import ceil
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import jensenshannon
from sklearn.metrics import roc_auc_score

from .data import load_prices
from .hidden_markov import (
    CategoricalHMM,
    fit_categorical_hmm,
    forward_backward,
    forward_filter,
    sequence_log_likelihoods,
)
from .shmm import (
    METHOD_IDS,
    AmbiguityThresholdUnavailable,
    RRRefinementError,
    ShmmSettings,
    _encode_contexts,
    _prepare_shmm_returns,
    _training_threshold,
    apply_rejection_policy,
    fit_rr_approximation,
    fit_rr_original,
    most_likely_aggregate_states,
    rr_original_test_posteriors,
    select_rejection_policy,
    state_statistics,
)

DEFAULT_COVERAGE_BOUNDS: tuple[float, ...] = tuple(
    round(0.1 * i, 1) for i in range(1, 11)
)
DEFAULT_BOOTSTRAP_RESAMPLES = 5000
DEFAULT_BOOTSTRAP_SEED = 20261220
DEFAULT_PRIMARY_BLOCK_LENGTH = 20
DEFAULT_BLOCK_LENGTHS: tuple[int, ...] = (10, 20, 50, 60)
DEFAULT_H05_HMM_SMOOTHING = 1e-6
DEFAULT_H05_MARKOV_ALPHA = 1.0
DEFAULT_PERMUTATION_SEED = 20261220
MATERIALITY_H01_H03 = 0.02
MATERIALITY_H04_BSS = 0.02
MATERIALITY_H05_REL_LOGLOSS = 0.02
MIN_MATURE_TARGETS = 500
MIN_ACCEPTED_SAMPLES = 100
MIN_FOLDS = 10
MAX_INVALID_BOOTSTRAP_RATIO = 0.05
N_HYPOTHESES = 5


def _clean_num(value: Any) -> float | None:
    if value is None:
        return None
    fval = float(value)
    return fval if math.isfinite(fval) else None


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _binary_log_loss(y: np.ndarray, p_up: np.ndarray) -> np.ndarray:
    eps = 1e-15
    p = np.clip(np.asarray(p_up, dtype=float), eps, 1.0 - eps)
    yy = np.asarray(y, dtype=float)
    return -(yy * np.log(p) + (1.0 - yy) * np.log(1.0 - p))


def predict_next_direction_probs(
    model: CategoricalHMM,
    filtered_posteriors: np.ndarray,
    last_contexts: np.ndarray,
    *,
    obs_length: int = 3,
    smoothing: float = DEFAULT_H05_HMM_SMOOTHING,
) -> np.ndarray:
    """Compute causal P(d_t = 1 | o_{1:t}, model) by normalizing overlap-compatible next symbols.

    Given context o_t = (d_{t-l}, ..., d_{t-1}), the next observation o_{t+1} shares the
    lower (l - 1) bits as prefix, so only two symbols are compatible:
        o^(0) = ((o_t & mask) << 1) | 0
        o^(1) = ((o_t & mask) << 1) | 1
    where mask = 2**(l - 1) - 1.
    """
    alpha = np.asarray(filtered_posteriors, dtype=float)
    ctx = np.asarray(last_contexts, dtype=np.int64)
    if alpha.ndim != 2 or len(alpha) != len(ctx):
        raise ValueError("Filtered posteriors and context vector must align")
    if obs_length < 1:
        raise ValueError("Observation length must be positive")
    mask = (1 << (obs_length - 1)) - 1
    prefix = ctx & mask
    sym0 = prefix << 1
    sym1 = sym0 | 1

    pi_next = alpha @ model.transition
    q_all = pi_next @ model.emission
    rows = np.arange(len(ctx))
    p0 = q_all[rows, sym0] + float(smoothing)
    p1 = q_all[rows, sym1] + float(smoothing)
    denom = p0 + p1
    out = np.where(denom > 0.0, p1 / np.where(denom > 0.0, denom, 1.0), 0.5)
    return out


def _fit_markov_order1(
    train_directions: np.ndarray,
    *,
    alpha: float = DEFAULT_H05_MARKOV_ALPHA,
) -> np.ndarray:
    """Estimate P(d_t = 1 | d_{t-1}) with symmetric Laplace smoothing."""
    d = np.asarray(train_directions, dtype=np.int64)
    probs = np.full(2, 0.5, dtype=float)
    if len(d) < 2:
        return probs
    prev_d = d[:-1]
    next_d = d[1:]
    for state in (0, 1):
        mask = prev_d == state
        c0 = float(np.sum(mask & (next_d == 0)))
        c1 = float(np.sum(mask & (next_d == 1)))
        probs[state] = (c1 + alpha) / (c0 + c1 + 2.0 * alpha)
    return probs


def _hard_state_statistics(
    posterior: np.ndarray,
    targets: np.ndarray,
    state_labels: np.ndarray,
) -> tuple[np.ndarray, float]:
    """Compute hard-assignment training state risks and consistent hard-assignment baseline."""
    hard_states = np.argmax(posterior, axis=1)
    n_states = posterior.shape[1]
    risks = np.full(n_states, 0.5, dtype=float)
    errors = (targets != state_labels[hard_states]).astype(float)
    for s in range(n_states):
        mask = hard_states == s
        if mask.any():
            risks[s] = float(errors[mask].mean())
    baseline_err = float(errors.mean()) if len(errors) else 0.5
    return risks, baseline_err


def _state_policy_mask(
    states: np.ndarray,
    visit_rates: np.ndarray,
    risks: np.ndarray,
    *,
    coverage_bound: float,
    randomized: bool,
    seed: int,
    accept_all_valid: bool = False,
) -> tuple[np.ndarray, float, float]:
    """Return (accepted_bool, training_expected_rejection, expected_test_rejection_mean)."""
    if accept_all_valid:
        accepted = np.ones(len(states), dtype=bool)
        return accepted, 0.0, 0.0
    rejection_budget = float(np.clip(1.0 - coverage_bound, 0.0, 1.0))
    policy = select_rejection_policy(
        visit_rates, risks, rejection_budget, randomized=randomized
    )
    decisions = apply_rejection_policy(states, policy, seed=seed)
    return (
        decisions.accepted,
        float(policy.expected_rejection_rate),
        float(decisions.expected_rejection_rate.mean()) if len(states) else 0.0,
    )


def _ambiguity_policy_mask(
    training_confidence: np.ndarray,
    test_confidence: np.ndarray,
    *,
    coverage_bound: float,
    accept_all_valid: bool = False,
) -> tuple[np.ndarray, float, float]:
    if accept_all_valid:
        return np.ones(len(test_confidence), dtype=bool), 0.0, 0.0
    rejection_budget = float(np.clip(1.0 - coverage_bound, 0.0, 1.0))
    threshold = _training_threshold(training_confidence, rejection_budget)
    accepted = test_confidence >= threshold
    train_rej = float(np.mean(training_confidence < threshold))
    exp_test_rej = float(np.mean(~accepted)) if len(test_confidence) else 0.0
    return accepted, train_rej, exp_test_rej


_DEFAULT_SETTINGS = ShmmSettings()


CHECKPOINT_SCHEMA_VERSION = 1
CANONICAL_RESULT_FILES = (
    "predictions.csv",
    "outcomes.csv",
    "risk_coverage_metrics.csv",
    "common_coverage_comparison.csv",
    "fold_diagnostics.csv",
    "h04_state_risk.json",
    "h05_market_state.json",
    "state_stability.json",
    "hypotheses.json",
)


def _implementation_sha256() -> dict[str, str]:
    here = Path(__file__).resolve().parent
    return {
        name: _sha256_file(here / name)
        for name in ("shmm_study.py", "shmm.py", "hidden_markov.py")
    }


def _build_execution_fingerprint(
    *,
    input_sha256: str,
    manifest_sha256: str,
    instrument: str,
    member: str,
    price_column: str,
    start: str,
    end: str,
    settings: ShmmSettings,
    coverage_bounds: tuple[float, ...],
    h05_hmm_smoothing: float,
    h05_markov_alpha: float,
) -> str:
    payload = {
        "checkpoint_schema_version": CHECKPOINT_SCHEMA_VERSION,
        "implementation_sha256": _implementation_sha256(),
        "input_sha256": input_sha256,
        "manifest_sha256": manifest_sha256,
        "instrument": instrument,
        "member": member,
        "price_column": price_column,
        "sample_start": start,
        "sample_end": end,
        "settings": {
            "training_window": settings.training_window,
            "test_window": settings.test_window,
            "hidden_states": settings.hidden_states,
            "observation_length": settings.observation_length,
            "ambiguity_hidden_states": settings.ambiguity_hidden_states,
            "ambiguity_sequence_length": settings.ambiguity_sequence_length,
            "restarts": settings.restarts,
            "max_iter": settings.max_iter,
            "rr_visit_bound": settings.rr_visit_bound,
            "rr_max_refinements": settings.rr_max_refinements,
            "rr_approximation_depth": settings.rr_approximation_depth,
            "seed": settings.seed,
            "methods": list(settings.methods),
        },
        "coverage_bounds": [float(c) for c in coverage_bounds],
        "h05_hmm_smoothing": float(h05_hmm_smoothing),
        "h05_markov_alpha": float(h05_markov_alpha),
        "runtime": _runtime_info(),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _serialize_fold_payload(out: dict[str, Any]) -> dict[str, Any]:
    def _clean_row(r: dict[str, Any]) -> dict[str, Any]:
        return {
            k: (None if isinstance(v, float) and not math.isfinite(v) else v)
            for k, v in r.items()
        }

    models_ser = []
    for fm in out["fold_models"]:
        m = fm["model"]
        models_ser.append(
            {
                "fold": int(fm["fold"]),
                "train_start_idx": int(fm["train_start_idx"]),
                "train_end_idx": int(fm["train_end_idx"]),
                "training_cutoff": fm["training_cutoff"],
                "model": {
                    "initial": m.initial.tolist(),
                    "transition": m.transition.tolist(),
                    "emission": m.emission.tolist(),
                },
                "occupancy": fm["occupancy"].tolist(),
                "state_risks": fm["state_risks"].tolist(),
                "state_returns_mean": [
                    None if not math.isfinite(float(x)) else float(x)
                    for x in fm["state_returns_mean"]
                ],
                "state_returns_std": [
                    None if not math.isfinite(float(x)) else float(x)
                    for x in fm["state_returns_std"]
                ],
                "train_directions": fm["train_directions"].tolist(),
                "train_log_likelihood": float(fm["train_log_likelihood"]),
            }
        )
    return {
        "fold": int(out["fold"]),
        "pred_rows": [_clean_row(r) for r in out["pred_rows"]],
        "policy_rows": [_clean_row(r) for r in out["policy_rows"]],
        "h04_rows": [_clean_row(r) for r in out["h04_rows"]],
        "h05_rows": [_clean_row(r) for r in out["h05_rows"]],
        "fold_models": models_ser,
        "meta": out["meta"],
    }


def _deserialize_fold_payload(payload: dict[str, Any]) -> dict[str, Any]:
    def _restore_row(r: dict[str, Any]) -> dict[str, Any]:
        out = dict(r)
        for num_key in (
            "prediction",
            "state_visit_rate",
            "state_risk",
            "posterior_confidence",
            "confidence",
        ):
            if num_key in out and out[num_key] is None:
                out[num_key] = np.nan
        return out

    models_des = []
    for fm in payload["fold_models"]:
        m_dict = fm["model"]
        models_des.append(
            {
                "fold": int(fm["fold"]),
                "train_start_idx": int(fm["train_start_idx"]),
                "train_end_idx": int(fm["train_end_idx"]),
                "training_cutoff": fm["training_cutoff"],
                "model": CategoricalHMM(
                    initial=np.asarray(m_dict["initial"], dtype=float),
                    transition=np.asarray(m_dict["transition"], dtype=float),
                    emission=np.asarray(m_dict["emission"], dtype=float),
                ),
                "occupancy": np.asarray(fm["occupancy"], dtype=float),
                "state_risks": np.asarray(fm["state_risks"], dtype=float),
                "state_returns_mean": np.asarray(
                    [
                        np.nan if x is None else float(x)
                        for x in fm["state_returns_mean"]
                    ],
                    dtype=float,
                ),
                "state_returns_std": np.asarray(
                    [
                        np.nan if x is None else float(x)
                        for x in fm["state_returns_std"]
                    ],
                    dtype=float,
                ),
                "train_directions": np.asarray(fm["train_directions"], dtype=np.int64),
                "train_log_likelihood": float(fm["train_log_likelihood"]),
            }
        )
    return {
        "fold": int(payload["fold"]),
        "pred_rows": [_restore_row(r) for r in payload["pred_rows"]],
        "policy_rows": payload["policy_rows"],
        "h04_rows": payload["h04_rows"],
        "h05_rows": payload["h05_rows"],
        "fold_models": models_des,
        "meta": payload["meta"],
        "cache_hit": True,
        "elapsed_seconds": 0.0,
    }


def _canonical_json_sha256(obj: Any) -> str:
    encoded = json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _run_one_fold(args: tuple[Any, ...]) -> dict[str, Any]:
    (
        fold,
        target_start,
        return_dates,
        returns,
        directions,
        instrument,
        settings,
        coverage_bounds,
        h05_hmm_smoothing,
        h05_markov_alpha,
        checkpoint_dir_str,
        execution_fingerprint,
    ) = args
    import os
    import threading
    import time

    train_start_chk = target_start - settings.training_window
    train_end_chk = target_start
    test_end_chk = min(target_start + settings.test_window, len(directions))
    training_cutoff_chk = return_dates[train_end_chk - 1].date().isoformat()
    expected_identity = {
        "checkpoint_schema_version": CHECKPOINT_SCHEMA_VERSION,
        "execution_fingerprint": execution_fingerprint,
        "fold": int(fold),
        "training_cutoff": training_cutoff_chk,
        "train_start_idx": int(train_start_chk),
        "train_end_idx": int(train_end_chk),
        "test_end_idx": int(test_end_chk),
    }

    ckpt_path = (
        Path(checkpoint_dir_str) / f"fold-{fold:05d}.json"
        if checkpoint_dir_str
        else None
    )
    if ckpt_path is not None and ckpt_path.is_file():
        try:
            wrapper = json.loads(ckpt_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ValueError(
                f"Corrupted JSON checkpoint {ckpt_path.name}: {exc}"
            ) from exc
        if (
            not isinstance(wrapper, dict)
            or "identity" not in wrapper
            or "payload" not in wrapper
            or "payload_sha256" not in wrapper
        ):
            raise ValueError(f"Invalid JSON checkpoint envelope in {ckpt_path.name}")
        if wrapper["identity"] != expected_identity:
            raise ValueError(
                f"Checkpoint fingerprint/identity mismatch in {ckpt_path.name}: incompatible study parameters, data, or version"
            )
        actual_payload_sha = _canonical_json_sha256(wrapper["payload"])
        if actual_payload_sha != wrapper["payload_sha256"]:
            raise ValueError(
                f"Checkpoint integrity checksum mismatch in {ckpt_path.name}"
            )
        return _deserialize_fold_payload(wrapper["payload"])

    t0 = time.perf_counter()
    # Reuse the exact single-fold math by slicing only the fold window
    # (returns[train_start : test_end] => close series with length test_end - train_start + 1)
    train_start = target_start - settings.training_window
    train_end = target_start
    test_end = min(target_start + settings.test_window, len(directions))
    test_targets = np.arange(train_end, test_end, dtype=np.int64)
    is_partial_fold = len(test_targets) < settings.test_window
    training_cutoff = return_dates[train_end - 1].date().isoformat()
    fold_seed = settings.seed + fold * 10000
    state_methods = {"naive", "rli", "rr-original", "rr-approximation"}

    pred_rows: list[dict[str, Any]] = []
    policy_rows: list[dict[str, Any]] = []
    h04_rows: list[dict[str, Any]] = []
    h05_rows: list[dict[str, Any]] = []
    fold_models: list[dict[str, Any]] = []
    meta = {
        "fold": fold,
        "train_start_date": return_dates[train_start].date().isoformat(),
        "training_cutoff": training_cutoff,
        "test_start_date": return_dates[train_end].date().isoformat(),
        "test_end_date": return_dates[test_end - 1].date().isoformat(),
        "n_test_targets": len(test_targets),
        "is_partial_fold": bool(is_partial_fold),
        "rr_original_abstained": False,
        "ambiguity_abstained": False,
        "rr_leaf_count": None,
        "rr_approx_leaf_count": None,
    }
    policy_specs: list[tuple[str, float, bool]] = [
        (f"coverage_{cb:.1f}", float(cb), False) for cb in coverage_bounds
    ]
    policy_specs.append(("accept_all_valid", 1.0, True))

    if set(settings.methods) & state_methods:
        train_targets = np.arange(
            train_start + settings.observation_length, train_end, dtype=np.int64
        )
        train_observations = _encode_contexts(
            directions, train_targets, settings.observation_length
        )
        training_labels = directions[train_targets]
        root_fit = fit_categorical_hmm(
            [train_observations],
            n_states=settings.hidden_states,
            n_symbols=2**settings.observation_length,
            restarts=settings.restarts,
            seed=fold_seed,
            max_iter=settings.max_iter,
        )
        root = root_fit.model
        root_train_posterior, _, _ = forward_backward(root, train_observations)
        root_stats = state_statistics(root_train_posterior, training_labels)
        root_baseline_pw = float(np.sum(root_stats.visit_rates * root_stats.risks))
        root_risks_hard, root_baseline_hard = _hard_state_statistics(
            root_train_posterior, training_labels, root_stats.labels
        )
        root_hard_train_states = np.argmax(root_train_posterior, axis=1)
        train_rets = returns[train_targets]
        state_ret_mean = np.full(root.n_states, np.nan, dtype=float)
        state_ret_std = np.full(root.n_states, np.nan, dtype=float)
        for s in range(root.n_states):
            m = root_hard_train_states == s
            if m.any():
                state_ret_mean[s] = float(train_rets[m].mean())
                state_ret_std[s] = (
                    float(train_rets[m].std(ddof=1)) if m.sum() > 1 else 0.0
                )
        fold_models.append(
            {
                "fold": fold,
                "train_start_idx": int(train_start),
                "train_end_idx": int(train_end),
                "training_cutoff": training_cutoff,
                "model": root,
                "occupancy": root_stats.visit_rates.copy(),
                "state_risks": root_stats.risks.copy(),
                "state_returns_mean": state_ret_mean,
                "state_returns_std": state_ret_std,
                "train_directions": directions[train_start:train_end].copy(),
                "train_log_likelihood": float(root_fit.log_likelihood),
            }
        )
        test_observations = _encode_contexts(
            directions, test_targets, settings.observation_length
        )
        all_observations = np.concatenate((train_observations, test_observations))
        root_test_posterior = forward_filter(root, all_observations)[
            len(train_observations) :
        ]
        root_test_states = np.argmax(root_test_posterior, axis=1)

        for idx, target in enumerate(test_targets):
            s_id = int(root_test_states[idx])
            actual_dir = int(directions[target])
            err = int(int(root_stats.labels[s_id]) != actual_dir)
            h04_rows.append(
                {
                    "method": "root",
                    "fold": fold,
                    "decision_date": return_dates[target - 1].date().isoformat(),
                    "target_end_date": return_dates[target].date().isoformat(),
                    "state_id": s_id,
                    "risk_pw": float(root_stats.risks[s_id]),
                    "baseline_pw": root_baseline_pw,
                    "risk_hard": float(root_risks_hard[s_id]),
                    "baseline_hard": root_baseline_hard,
                    "error": err,
                    "error_hard": err,
                }
            )

        p_up_hmm = predict_next_direction_probs(
            root,
            root_test_posterior,
            test_observations,
            obs_length=settings.observation_length,
            smoothing=h05_hmm_smoothing,
        )
        markov_probs = _fit_markov_order1(
            directions[train_start:train_end], alpha=h05_markov_alpha
        )
        prev_dirs = directions[test_targets - 1]
        p_up_markov = markov_probs[prev_dirs]
        bern_train = directions[train_start:train_end]
        p_up_bern = (float(bern_train.sum()) + h05_markov_alpha) / (
            len(bern_train) + 2.0 * h05_markov_alpha
        )
        for idx, target in enumerate(test_targets):
            actual_dir = int(directions[target])
            h05_rows.append(
                {
                    "fold": fold,
                    "decision_date": return_dates[target - 1].date().isoformat(),
                    "target_end_date": return_dates[target].date().isoformat(),
                    "actual_direction": actual_dir,
                    "p_up_hmm": float(p_up_hmm[idx]),
                    "p_up_markov": float(p_up_markov[idx]),
                    "p_up_bernoulli": float(p_up_bern),
                }
            )

        def _emit_state(
            method_name: str,
            states_arr: np.ndarray,
            posterior_arr: np.ndarray,
            visit_rates_arr: np.ndarray,
            risks_arr: np.ndarray,
            labels_arr: np.ndarray,
            paths_tuple: tuple[tuple[int, ...], ...],
            *,
            randomized: bool,
            seed_offset: int,
        ) -> None:
            preds_arr = labels_arr[states_arr]
            for idx, target in enumerate(test_targets):
                s_id = int(states_arr[idx])
                feature_end = return_dates[target - 1].date().isoformat()
                target_end = return_dates[target].date().isoformat()
                pred_id = f"shmm:{instrument}:{method_name}:{fold}:{target_end}"
                pred_rows.append(
                    {
                        "prediction_id": pred_id,
                        "instrument": instrument,
                        "fold": fold,
                        "is_partial_fold": bool(is_partial_fold),
                        "method": method_name,
                        "decision_date": feature_end,
                        "information_cutoff": feature_end,
                        "feature_end_date": feature_end,
                        "target_end_date": target_end,
                        "training_cutoff": training_cutoff,
                        "prediction": int(preds_arr[idx]),
                        "has_valid_direction": True,
                        "state_path": "/".join(str(p) for p in paths_tuple[s_id]),
                        "state_visit_rate": float(visit_rates_arr[s_id]),
                        "state_risk": float(risks_arr[s_id]),
                        "posterior_confidence": float(posterior_arr[idx, s_id]),
                        "confidence": np.nan,
                        "abstention_reason": None,
                        "actual": float(returns[target]),
                        "actual_direction": int(directions[target]),
                    }
                )
            for p_name, cb, acc_all in policy_specs:
                accepted, tr_exp, te_exp = _state_policy_mask(
                    states_arr,
                    visit_rates_arr,
                    risks_arr,
                    coverage_bound=cb,
                    randomized=randomized,
                    seed=fold_seed + seed_offset + round(cb * 100),
                    accept_all_valid=acc_all,
                )
                for idx, target in enumerate(test_targets):
                    target_end = return_dates[target].date().isoformat()
                    pred_id = f"shmm:{instrument}:{method_name}:{fold}:{target_end}"
                    policy_rows.append(
                        {
                            "prediction_id": pred_id,
                            "fold": fold,
                            "method": method_name,
                            "policy": p_name,
                            "coverage_bound": float(cb),
                            "rejection_budget": 0.0 if acc_all else round(1.0 - cb, 6),
                            "accepted": bool(accepted[idx]),
                            "has_valid_direction": True,
                            "training_expected_rejection_rate": tr_exp,
                            "expected_test_rejection_rate": te_exp,
                        }
                    )

        if "naive" in settings.methods:
            _emit_state(
                "naive",
                root_test_states,
                root_test_posterior,
                root_stats.visit_rates,
                root_stats.risks,
                root_stats.labels,
                tuple((s,) for s in range(root.n_states)),
                randomized=False,
                seed_offset=100,
            )
        if "rli" in settings.methods:
            _emit_state(
                "rli",
                root_test_states,
                root_test_posterior,
                root_stats.visit_rates,
                root_stats.risks,
                root_stats.labels,
                tuple((s,) for s in range(root.n_states)),
                randomized=True,
                seed_offset=200,
            )
        if "rr-original" in settings.methods:
            try:
                rr_orig = fit_rr_original(
                    root,
                    train_observations,
                    training_labels,
                    visit_bound=settings.rr_visit_bound,
                    restarts=settings.restarts,
                    refinement_states=settings.hidden_states,
                    seed=fold_seed + 2000,
                    max_iter=settings.max_iter,
                    max_refinements=settings.rr_max_refinements,
                )
                rr_post = rr_original_test_posteriors(
                    rr_orig, train_observations, test_observations
                )
                rr_states = most_likely_aggregate_states(rr_post, rr_orig.leaf_paths)
                meta["rr_leaf_count"] = len(rr_orig.leaf_paths)
                rr_train_post, _, _ = forward_backward(
                    rr_orig.model, train_observations
                )
                rr_base_pw = float(np.sum(rr_orig.visit_rates * rr_orig.risks))
                rr_risks_hard, rr_base_hard = _hard_state_statistics(
                    rr_train_post, training_labels, rr_orig.labels
                )
                for idx, target in enumerate(test_targets):
                    s_id = int(rr_states[idx])
                    actual_dir = int(directions[target])
                    err = int(int(rr_orig.labels[s_id]) != actual_dir)
                    h04_rows.append(
                        {
                            "method": "rr-original",
                            "fold": fold,
                            "decision_date": return_dates[target - 1]
                            .date()
                            .isoformat(),
                            "target_end_date": return_dates[target].date().isoformat(),
                            "state_id": s_id,
                            "risk_pw": float(rr_orig.risks[s_id]),
                            "baseline_pw": rr_base_pw,
                            "risk_hard": float(rr_risks_hard[s_id]),
                            "baseline_hard": rr_base_hard,
                            "error": err,
                            "error_hard": err,
                        }
                    )
                _emit_state(
                    "rr-original",
                    rr_states,
                    rr_post,
                    rr_orig.visit_rates,
                    rr_orig.risks,
                    rr_orig.labels,
                    rr_orig.leaf_paths,
                    randomized=False,
                    seed_offset=300,
                )
            except RRRefinementError as error:
                meta["rr_original_abstained"] = True
                reason = str(error)
                for target in test_targets:
                    feature_end = return_dates[target - 1].date().isoformat()
                    target_end = return_dates[target].date().isoformat()
                    pred_id = f"shmm:{instrument}:rr-original:{fold}:{target_end}"
                    pred_rows.append(
                        {
                            "prediction_id": pred_id,
                            "instrument": instrument,
                            "fold": fold,
                            "is_partial_fold": bool(is_partial_fold),
                            "method": "rr-original",
                            "decision_date": feature_end,
                            "information_cutoff": feature_end,
                            "feature_end_date": feature_end,
                            "target_end_date": target_end,
                            "training_cutoff": training_cutoff,
                            "prediction": np.nan,
                            "has_valid_direction": False,
                            "state_path": None,
                            "state_visit_rate": np.nan,
                            "state_risk": np.nan,
                            "posterior_confidence": np.nan,
                            "confidence": np.nan,
                            "abstention_reason": reason,
                            "actual": float(returns[target]),
                            "actual_direction": int(directions[target]),
                        }
                    )
                    for p_name, cb, acc_all in policy_specs:
                        policy_rows.append(
                            {
                                "prediction_id": pred_id,
                                "fold": fold,
                                "method": "rr-original",
                                "policy": p_name,
                                "coverage_bound": float(cb),
                                "rejection_budget": 0.0
                                if acc_all
                                else round(1.0 - cb, 6),
                                "accepted": False,
                                "has_valid_direction": False,
                                "training_expected_rejection_rate": 1.0,
                                "expected_test_rejection_rate": 1.0,
                            }
                        )
        if "rr-approximation" in settings.methods:
            rr_approx = fit_rr_approximation(
                root,
                train_observations,
                training_labels,
                test_observations,
                visit_bound=settings.rr_visit_bound,
                child_restarts=settings.restarts,
                seed=fold_seed + 3000,
                max_iter=settings.max_iter,
                max_depth=settings.rr_approximation_depth,
            )
            rra_states = np.argmax(rr_approx.test_leaf_posterior, axis=1)
            meta["rr_approx_leaf_count"] = len(rr_approx.leaf_paths)
            rra_base_pw = float(np.sum(rr_approx.visit_rates * rr_approx.risks))
            rra_risks_hard, rra_base_hard = _hard_state_statistics(
                rr_approx.train_leaf_posterior, training_labels, rr_approx.labels
            )
            for idx, target in enumerate(test_targets):
                s_id = int(rra_states[idx])
                actual_dir = int(directions[target])
                err = int(int(rr_approx.labels[s_id]) != actual_dir)
                h04_rows.append(
                    {
                        "method": "rr-approximation",
                        "fold": fold,
                        "decision_date": return_dates[target - 1].date().isoformat(),
                        "target_end_date": return_dates[target].date().isoformat(),
                        "state_id": s_id,
                        "risk_pw": float(rr_approx.risks[s_id]),
                        "baseline_pw": rra_base_pw,
                        "risk_hard": float(rra_risks_hard[s_id]),
                        "baseline_hard": rra_base_hard,
                        "error": err,
                        "error_hard": err,
                    }
                )
            _emit_state(
                "rr-approximation",
                rra_states,
                rr_approx.test_leaf_posterior,
                rr_approx.visit_rates,
                rr_approx.risks,
                rr_approx.labels,
                rr_approx.leaf_paths,
                randomized=False,
                seed_offset=400,
            )

    if "ambiguity" in settings.methods:
        amb_train_targets = np.arange(
            train_start + settings.ambiguity_sequence_length,
            train_end,
            dtype=np.int64,
        )
        amb_train = np.stack(
            [
                directions[i - settings.ambiguity_sequence_length : i]
                for i in amb_train_targets
            ]
        )
        amb_labels = directions[amb_train_targets]
        amb_test = np.stack(
            [
                directions[i - settings.ambiguity_sequence_length : i]
                for i in test_targets
            ]
        )
        try:
            models = {}
            for direction in (0, 1):
                cls_seqs = amb_train[amb_labels == direction]
                if not len(cls_seqs):
                    raise AmbiguityThresholdUnavailable(
                        f"Training window has no class {direction} sequences"
                    )
                models[direction] = fit_categorical_hmm(
                    cls_seqs,
                    n_states=settings.ambiguity_hidden_states,
                    n_symbols=2,
                    restarts=settings.restarts,
                    seed=fold_seed + 5000 + direction,
                    max_iter=settings.max_iter,
                ).model
            tr_diff = (
                sequence_log_likelihoods(models[1], amb_train)
                - sequence_log_likelihoods(models[0], amb_train)
            ) / amb_train.shape[1]
            te_diff = (
                sequence_log_likelihoods(models[1], amb_test)
                - sequence_log_likelihoods(models[0], amb_test)
            ) / amb_test.shape[1]
            tr_conf = np.abs(tr_diff)
            te_conf = np.abs(te_diff)
            te_preds = (te_diff >= 0).astype(np.int64)
            for idx, target in enumerate(test_targets):
                feature_end = return_dates[target - 1].date().isoformat()
                target_end = return_dates[target].date().isoformat()
                pred_id = f"shmm:{instrument}:ambiguity:{fold}:{target_end}"
                pred_rows.append(
                    {
                        "prediction_id": pred_id,
                        "instrument": instrument,
                        "fold": fold,
                        "is_partial_fold": bool(is_partial_fold),
                        "method": "ambiguity",
                        "decision_date": feature_end,
                        "information_cutoff": feature_end,
                        "feature_end_date": feature_end,
                        "target_end_date": target_end,
                        "training_cutoff": training_cutoff,
                        "prediction": int(te_preds[idx]),
                        "has_valid_direction": True,
                        "state_path": None,
                        "state_visit_rate": np.nan,
                        "state_risk": np.nan,
                        "posterior_confidence": np.nan,
                        "confidence": float(te_conf[idx]),
                        "abstention_reason": None,
                        "actual": float(returns[target]),
                        "actual_direction": int(directions[target]),
                    }
                )
            for p_name, cb, acc_all in policy_specs:
                accepted, tr_exp, te_exp = _ambiguity_policy_mask(
                    tr_conf, te_conf, coverage_bound=cb, accept_all_valid=acc_all
                )
                for idx, target in enumerate(test_targets):
                    target_end = return_dates[target].date().isoformat()
                    pred_id = f"shmm:{instrument}:ambiguity:{fold}:{target_end}"
                    policy_rows.append(
                        {
                            "prediction_id": pred_id,
                            "fold": fold,
                            "method": "ambiguity",
                            "policy": p_name,
                            "coverage_bound": float(cb),
                            "rejection_budget": 0.0 if acc_all else round(1.0 - cb, 6),
                            "accepted": bool(accepted[idx]),
                            "has_valid_direction": True,
                            "training_expected_rejection_rate": tr_exp,
                            "expected_test_rejection_rate": te_exp,
                        }
                    )
        except AmbiguityThresholdUnavailable as error:
            meta["ambiguity_abstained"] = True
            reason = str(error)
            for target in test_targets:
                feature_end = return_dates[target - 1].date().isoformat()
                target_end = return_dates[target].date().isoformat()
                pred_id = f"shmm:{instrument}:ambiguity:{fold}:{target_end}"
                pred_rows.append(
                    {
                        "prediction_id": pred_id,
                        "instrument": instrument,
                        "fold": fold,
                        "is_partial_fold": bool(is_partial_fold),
                        "method": "ambiguity",
                        "decision_date": feature_end,
                        "information_cutoff": feature_end,
                        "feature_end_date": feature_end,
                        "target_end_date": target_end,
                        "training_cutoff": training_cutoff,
                        "prediction": np.nan,
                        "has_valid_direction": False,
                        "state_path": None,
                        "state_visit_rate": np.nan,
                        "state_risk": np.nan,
                        "posterior_confidence": np.nan,
                        "confidence": np.nan,
                        "abstention_reason": reason,
                        "actual": float(returns[target]),
                        "actual_direction": int(directions[target]),
                    }
                )
                for p_name, cb, acc_all in policy_specs:
                    policy_rows.append(
                        {
                            "prediction_id": pred_id,
                            "fold": fold,
                            "method": "ambiguity",
                            "policy": p_name,
                            "coverage_bound": float(cb),
                            "rejection_budget": 0.0 if acc_all else round(1.0 - cb, 6),
                            "accepted": False,
                            "has_valid_direction": False,
                            "training_expected_rejection_rate": 1.0,
                            "expected_test_rejection_rate": 1.0,
                        }
                    )

    out = {
        "fold": fold,
        "pred_rows": pred_rows,
        "policy_rows": policy_rows,
        "h04_rows": h04_rows,
        "h05_rows": h05_rows,
        "fold_models": fold_models,
        "meta": meta,
        "cache_hit": False,
        "elapsed_seconds": time.perf_counter() - t0,
    }
    if ckpt_path is not None:
        ckpt_path.parent.mkdir(parents=True, exist_ok=True)
        ser_payload = _serialize_fold_payload(out)
        wrapper = {
            "identity": expected_identity,
            "payload_sha256": _canonical_json_sha256(ser_payload),
            "payload": ser_payload,
        }
        tmp = ckpt_path.with_name(
            f"{ckpt_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        tmp.write_text(
            json.dumps(wrapper, sort_keys=True, separators=(",", ":"), allow_nan=False),
            encoding="utf-8",
        )
        os.replace(tmp, ckpt_path)
    print(
        f"[shmm_study] fold {fold} ({training_cutoff}) done in {out['elapsed_seconds']:.1f}s",
        flush=True,
    )
    return out


def shmm_shared_fit_stream(
    close: pd.Series,
    instrument: str,
    start: str,
    end: str,
    settings: ShmmSettings = _DEFAULT_SETTINGS,
    *,
    coverage_bounds: tuple[float, ...] = DEFAULT_COVERAGE_BOUNDS,
    h05_hmm_smoothing: float = DEFAULT_H05_HMM_SMOOTHING,
    h05_markov_alpha: float = DEFAULT_H05_MARKOV_ALPHA,
    workers: int = 1,
    checkpoint_dir: Path | None = None,
    execution_fingerprint: str | None = None,
) -> dict[str, Any]:
    """Fit each fold's sHMM models once and emit shared predictions, policies, H04/H05, and fold metadata."""
    from concurrent.futures import ProcessPoolExecutor

    return_dates, returns, directions = _prepare_shmm_returns(
        close, start, end, settings
    )
    total_folds = ceil(
        (len(directions) - settings.training_window) / settings.test_window
    )
    ckpt_str = str(checkpoint_dir) if checkpoint_dir is not None else None
    if execution_fingerprint is None:
        execution_fingerprint = _build_execution_fingerprint(
            input_sha256="unspecified",
            manifest_sha256="unspecified",
            instrument=instrument,
            member="unspecified",
            price_column="Close",
            start=start,
            end=end,
            settings=settings,
            coverage_bounds=coverage_bounds,
            h05_hmm_smoothing=h05_hmm_smoothing,
            h05_markov_alpha=h05_markov_alpha,
        )
    tasks = []
    target_start = settings.training_window
    fold = 0
    while target_start < len(directions) and fold < total_folds:
        tasks.append(
            (
                fold,
                target_start,
                return_dates,
                returns,
                directions,
                instrument,
                settings,
                coverage_bounds,
                h05_hmm_smoothing,
                h05_markov_alpha,
                ckpt_str,
                execution_fingerprint,
            )
        )
        target_start = min(target_start + settings.test_window, len(directions))
        fold += 1

    if workers > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(max_workers=int(workers)) as pool:
            results = list(pool.map(_run_one_fold, tasks))
    else:
        results = [_run_one_fold(t) for t in tasks]

    results.sort(key=lambda r: r["fold"])
    pred_rows: list[dict[str, Any]] = []
    policy_rows: list[dict[str, Any]] = []
    h04_rows: list[dict[str, Any]] = []
    h05_rows: list[dict[str, Any]] = []
    fold_models: list[dict[str, Any]] = []
    fold_meta: list[dict[str, Any]] = []
    for r in results:
        pred_rows.extend(r["pred_rows"])
        policy_rows.extend(r["policy_rows"])
        h04_rows.extend(r["h04_rows"])
        h05_rows.extend(r["h05_rows"])
        fold_models.extend(r["fold_models"])
        fold_meta.append(r["meta"])

    return {
        "predictions": pd.DataFrame.from_records(pred_rows),
        "policy_decisions": pd.DataFrame.from_records(policy_rows),
        "h04_records": pd.DataFrame.from_records(h04_rows),
        "h05_records": pd.DataFrame.from_records(h05_rows),
        "fold_models": fold_models,
        "fold_meta": pd.DataFrame.from_records(fold_meta),
        "n_returns": len(directions),
        "total_folds": int(total_folds),
        "n_full_folds": int(sum(1 for f in fold_meta if not f["is_partial_fold"])),
        "n_partial_folds": int(sum(1 for f in fold_meta if f["is_partial_fold"])),
        "trained_folds": int(sum(1 for r in results if not r.get("cache_hit", False))),
        "checkpoint_cache_hits": int(
            sum(1 for r in results if r.get("cache_hit", False))
        ),
        "execution_fingerprint": execution_fingerprint,
    }


def _single_h04_metrics(
    risk: np.ndarray, baseline: np.ndarray, error: np.ndarray, n_bins: int = 5
) -> dict[str, Any]:
    if len(error) == 0:
        return {
            "n": 0,
            "brier_state": None,
            "brier_baseline": None,
            "brier_improvement": None,
            "bss": None,
            "auroc": None,
            "ece": None,
            "calibration_bins": [],
        }
    r = np.asarray(risk, dtype=float)
    b = np.asarray(baseline, dtype=float)
    e = np.asarray(error, dtype=float)
    bs_state = float(np.mean((r - e) ** 2))
    bs_base = float(np.mean((b - e) ** 2))
    imp = bs_base - bs_state
    bss = (1.0 - bs_state / bs_base) if bs_base > 0.0 else None
    auroc = (
        float(roc_auc_score(e, r))
        if len(np.unique(e)) == 2 and len(np.unique(r)) > 1
        else None
    )
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    bins = []
    ece = 0.0
    for i in range(n_bins):
        lo, hi = edges[i], edges[i + 1]
        if i == n_bins - 1:
            mask = (r >= lo) & (r <= hi)
        else:
            mask = (r >= lo) & (r < hi)
        cnt = int(mask.sum())
        if cnt > 0:
            mean_pred = float(r[mask].mean())
            mean_obs = float(e[mask].mean())
            ece += (cnt / len(e)) * abs(mean_pred - mean_obs)
            bins.append(
                {
                    "bin": f"[{lo:.2f},{hi:.2f}]",
                    "count": cnt,
                    "mean_predicted_risk": mean_pred,
                    "mean_realized_error": mean_obs,
                }
            )
    return {
        "n": len(e),
        "brier_state": _clean_num(bs_state),
        "brier_baseline": _clean_num(bs_base),
        "brier_improvement": _clean_num(imp),
        "bss": _clean_num(bss),
        "auroc": _clean_num(auroc),
        "ece": _clean_num(ece),
        "calibration_bins": bins,
    }


def evaluate_state_risk_h04(h04_records: pd.DataFrame) -> dict[str, Any]:
    """Evaluate H04 State Risk (posterior-weighted primary + hard-assignment sensitivity)."""
    if h04_records.empty:
        return {}
    result: dict[str, Any] = {}
    for method, grp in h04_records.groupby("method", sort=True):
        pw = _single_h04_metrics(
            grp["risk_pw"].to_numpy(),
            grp["baseline_pw"].to_numpy(),
            grp["error"].to_numpy(),
        )
        hard = _single_h04_metrics(
            grp["risk_hard"].to_numpy(),
            grp["baseline_hard"].to_numpy(),
            grp["error_hard"].to_numpy(),
        )
        result[str(method)] = {
            "n_folds": int(grp["fold"].nunique()),
            "posterior_weighted": pw,
            "hard_assignment": hard,
        }
    return result


def evaluate_next_direction_h05(h05_records: pd.DataFrame) -> dict[str, Any]:
    """Evaluate H05 causal next-direction log loss vs 1st-order Markov and Bernoulli."""
    if h05_records.empty:
        return {
            "n": 0,
            "n_folds": 0,
            "hmm_log_loss": None,
            "markov_log_loss": None,
            "bernoulli_log_loss": None,
            "log_loss_improvement": None,
            "relative_improvement": None,
            "hmm_vs_bernoulli_improvement": None,
        }
    y = h05_records["actual_direction"].to_numpy(dtype=float)
    l_hmm = _binary_log_loss(y, h05_records["p_up_hmm"].to_numpy(dtype=float))
    l_mkv = _binary_log_loss(y, h05_records["p_up_markov"].to_numpy(dtype=float))
    l_brn = _binary_log_loss(y, h05_records["p_up_bernoulli"].to_numpy(dtype=float))
    m_hmm = float(l_hmm.mean())
    m_mkv = float(l_mkv.mean())
    m_brn = float(l_brn.mean())
    imp = m_mkv - m_hmm
    rel_imp = (imp / m_mkv) if m_mkv > 0.0 else None
    return {
        "n": len(y),
        "n_folds": int(h05_records["fold"].nunique()),
        "hmm_log_loss": _clean_num(m_hmm),
        "markov_log_loss": _clean_num(m_mkv),
        "bernoulli_log_loss": _clean_num(m_brn),
        "log_loss_improvement": _clean_num(imp),
        "relative_improvement": _clean_num(rel_imp),
        "hmm_vs_bernoulli_improvement": _clean_num(m_brn - m_hmm),
    }


def compute_shmm_random_controls(merged_df: pd.DataFrame) -> dict[str, Any]:
    """Compute exact within-fold Random-Coverage and Random-Direction expected risk on valid directions."""
    valid = merged_df[merged_df["has_valid_direction"].astype(bool)].copy()
    if valid.empty:
        return {
            "n_valid": 0,
            "matched_total_accepted": 0,
            "n_folds_with_accepted": 0,
            "random_coverage_expected_risk": None,
            "random_direction_expected_risk": None,
            "rd_identifiable": False,
        }
    valid["error"] = (
        valid["prediction"].to_numpy(dtype=int)
        != valid["actual_direction"].to_numpy(dtype=int)
    ).astype(float)
    total_acc = int(valid["accepted"].astype(bool).sum())
    if total_acc == 0:
        return {
            "n_valid": len(valid),
            "matched_total_accepted": 0,
            "n_folds_with_accepted": 0,
            "random_coverage_expected_risk": None,
            "random_direction_expected_risk": None,
            "rd_identifiable": False,
        }
    rc_num = 0.0
    rd_num = 0.0
    rd_ok = True
    folds_with_acc = 0
    for _, fblk in valid.groupby("fold", sort=True):
        k_blk = int(fblk["accepted"].astype(bool).sum())
        if k_blk == 0:
            continue
        folds_with_acc += 1
        rc_num += k_blk * float(fblk["error"].mean())
        for _, dgrp in fblk.groupby("prediction", sort=True):
            k_dir = int(dgrp["accepted"].astype(bool).sum())
            if k_dir == 0:
                continue
            if len(dgrp) == 0:
                rd_ok = False
            else:
                rd_num += k_dir * float(dgrp["error"].mean())
    return {
        "n_valid": len(valid),
        "matched_total_accepted": total_acc,
        "n_folds_with_accepted": folds_with_acc,
        "random_coverage_expected_risk": _clean_num(rc_num / total_acc),
        "random_direction_expected_risk": _clean_num(rd_num / total_acc)
        if rd_ok
        else None,
        "rd_identifiable": bool(rd_ok),
    }


def _circular_block_indices(
    n: int, block_length: int, rng: np.random.Generator
) -> np.ndarray:
    n_blocks = ceil(n / block_length)
    starts = rng.integers(0, n, size=n_blocks)
    offsets = np.arange(block_length)
    return (starts[:, None] + offsets[None, :]).ravel()[:n] % n


def _summarize_h(
    samples: np.ndarray,
    *,
    point_estimate: float | None,
    materiality_value: float | None,
    materiality_threshold: float,
    n_resamples: int,
    sample_ok: bool,
    sample_reason: str | None,
    identifiable: bool = True,
) -> dict[str, Any]:
    finite = samples[np.isfinite(samples)]
    n_valid = len(finite)
    n_invalid = int(n_resamples - n_valid)
    invalid_ratio = float(n_invalid / n_resamples) if n_resamples > 0 else 1.0
    if n_valid > 0:
        ci_95 = [float(np.quantile(finite, 0.025)), float(np.quantile(finite, 0.975))]
        half_alpha = (0.05 / float(N_HYPOTHESES)) / 2.0  # 0.005 -> 99% two-sided CI
        ci_99 = [
            float(np.quantile(finite, half_alpha)),
            float(np.quantile(finite, 1.0 - half_alpha)),
        ]
    else:
        ci_95 = [None, None]
        ci_99 = [None, None]

    if not identifiable:
        verdict = "inconclusive"
        reason = "unidentifiable_control"
    elif not sample_ok:
        verdict = "inconclusive"
        reason = sample_reason or "insufficient_sample"
    elif invalid_ratio > MAX_INVALID_BOOTSTRAP_RATIO:
        verdict = "inconclusive"
        reason = "excessive_invalid_bootstrap_resamples"
    elif (
        point_estimate is None
        or materiality_value is None
        or ci_99[0] is None
        or ci_99[1] is None
    ):
        verdict = "inconclusive"
        reason = "undefined_estimate_or_ci"
    elif ci_99[0] > 0.0 and materiality_value >= materiality_threshold:
        verdict = "supported"
        reason = "bonferroni_99_ci_above_zero_and_material"
    elif ci_99[1] <= 0.0:
        verdict = "no_positive_evidence"
        reason = "bonferroni_99_ci_at_or_below_zero"
    else:
        verdict = "inconclusive"
        reason = "ci_crosses_zero_or_below_materiality"

    return {
        "point_estimate": _clean_num(point_estimate),
        "materiality_metric": _clean_num(materiality_value),
        "materiality_threshold": float(materiality_threshold),
        "ci_95": [_clean_num(ci_95[0]), _clean_num(ci_95[1])],
        "ci_99_bonferroni": [_clean_num(ci_99[0]), _clean_num(ci_99[1])],
        "valid_resamples": int(n_valid),
        "invalid_resamples": int(n_invalid),
        "invalid_resample_ratio": float(invalid_ratio),
        "sample_requirement_met": bool(sample_ok),
        "identifiable": bool(identifiable),
        "verdict": verdict,
        "reason": reason,
    }


def evaluate_shmm_hypotheses(
    predictions: pd.DataFrame,
    policy_decisions: pd.DataFrame,
    h04_records: pd.DataFrame,
    h05_records: pd.DataFrame,
    *,
    bootstrap_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    block_lengths: tuple[int, ...] = DEFAULT_BLOCK_LENGTHS,
    primary_block_length: int = DEFAULT_PRIMARY_BLOCK_LENGTH,
    seed: int = DEFAULT_BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """Evaluate H01–H05 with paired circular moving-block bootstrap and Bonferroni 99% CIs."""
    # H01: Naive root full-sample accuracy minus Always-Up accuracy
    naive_p = (
        predictions[
            (predictions["method"] == "naive") & (predictions["has_valid_direction"])
        ]
        .sort_values("target_end_date")
        .reset_index(drop=True)
    )
    n_h01 = len(naive_p)
    f_h01 = int(naive_p["fold"].nunique()) if n_h01 else 0
    h01_ok = n_h01 >= MIN_MATURE_TARGETS and f_h01 >= MIN_FOLDS
    h01_correct = (
        naive_p["prediction"].to_numpy(dtype=int)
        == naive_p["actual_direction"].to_numpy(dtype=int)
    ).astype(float)
    h01_always_up = (naive_p["actual_direction"].to_numpy(dtype=int) == 1).astype(float)
    h01_pt = float(np.mean(h01_correct - h01_always_up)) if n_h01 else None

    # H02/H03: RLI coverage_bound=0.8 vs Random-Coverage / Random-Direction
    rli_p = predictions[
        (predictions["method"] == "rli") & (predictions["has_valid_direction"])
    ].copy()
    rli_pol = policy_decisions[
        (policy_decisions["method"] == "rli")
        & (policy_decisions["policy"] == "coverage_0.8")
    ][["prediction_id", "accepted"]]
    rli_m = (
        rli_p.merge(rli_pol, on="prediction_id", how="inner")
        .sort_values("target_end_date")
        .reset_index(drop=True)
    )
    ctrl_rli = compute_shmm_random_controls(rli_m)
    n_rli_acc = int(ctrl_rli["matched_total_accepted"])
    f_rli_acc = int(ctrl_rli["n_folds_with_accepted"])
    h02_ok = n_rli_acc >= MIN_ACCEPTED_SAMPLES and f_rli_acc >= MIN_FOLDS
    h03_ok = h02_ok
    if n_rli_acc > 0:
        rli_err = (
            rli_m["prediction"].to_numpy(dtype=int)
            != rli_m["actual_direction"].to_numpy(dtype=int)
        ).astype(float)
        rli_acc = rli_m["accepted"].to_numpy(dtype=bool)
        sel_risk = float(rli_err[rli_acc].mean())
        h02_pt = (
            ctrl_rli["random_coverage_expected_risk"] - sel_risk
            if ctrl_rli["random_coverage_expected_risk"] is not None
            else None
        )
        h03_pt = (
            ctrl_rli["random_direction_expected_risk"] - sel_risk
            if ctrl_rli["random_direction_expected_risk"] is not None
            else None
        )
    else:
        rli_err = np.array([], dtype=float)
        rli_acc = np.array([], dtype=bool)
        h02_pt = None
        h03_pt = None

    # H04: Root HMM posterior-weighted Brier loss improvement & BSS
    h04_root = (
        h04_records[h04_records["method"] == "root"]
        .sort_values("target_end_date")
        .reset_index(drop=True)
    )
    n_h04 = len(h04_root)
    f_h04 = int(h04_root["fold"].nunique()) if n_h04 else 0
    h04_ok = n_h04 >= MIN_MATURE_TARGETS and f_h04 >= MIN_FOLDS
    if n_h04:
        b_state_arr = (
            h04_root["risk_pw"].to_numpy(dtype=float)
            - h04_root["error"].to_numpy(dtype=float)
        ) ** 2
        b_base_arr = (
            h04_root["baseline_pw"].to_numpy(dtype=float)
            - h04_root["error"].to_numpy(dtype=float)
        ) ** 2
        h04_pt = float(np.mean(b_base_arr - b_state_arr))
        b_base_mean = float(np.mean(b_base_arr))
        h04_bss_pt = (
            (1.0 - float(np.mean(b_state_arr)) / b_base_mean)
            if b_base_mean > 0
            else None
        )
    else:
        b_state_arr = np.array([], dtype=float)
        b_base_arr = np.array([], dtype=float)
        h04_pt = None
        h04_bss_pt = None

    # H05: Root HMM vs 1st-order Markov observable next-direction log loss
    h05_s = h05_records.sort_values("target_end_date").reset_index(drop=True)
    n_h05 = len(h05_s)
    f_h05 = int(h05_s["fold"].nunique()) if n_h05 else 0
    h05_ok = n_h05 >= MIN_MATURE_TARGETS and f_h05 >= MIN_FOLDS
    if n_h05:
        y5 = h05_s["actual_direction"].to_numpy(dtype=float)
        l_hmm = _binary_log_loss(y5, h05_s["p_up_hmm"].to_numpy(dtype=float))
        l_mkv = _binary_log_loss(y5, h05_s["p_up_markov"].to_numpy(dtype=float))
        h05_pt = float(np.mean(l_mkv - l_hmm))
        l_mkv_mean = float(np.mean(l_mkv))
        h05_rel_pt = (h05_pt / l_mkv_mean) if l_mkv_mean > 0 else None
    else:
        l_hmm = np.array([], dtype=float)
        l_mkv = np.array([], dtype=float)
        h05_pt = None
        h05_rel_pt = None

    # Pre-encode fold & fold x direction codes for RLI H02/H03 bootstrap
    if len(rli_m):
        ckpt_codes, ckpt_uniques = pd.factorize(rli_m["fold"], sort=True)
        n_ckpt = len(ckpt_uniques)
        dir_codes = ckpt_codes * 2 + (
            rli_m["prediction"].to_numpy(dtype=int) > 0
        ).astype(int)
        n_dir = n_ckpt * 2
        rli_acc_f = rli_acc.astype(float)
        rli_err_acc = rli_err * rli_acc_f
    else:
        ckpt_codes = np.array([], dtype=np.int64)
        n_ckpt = 0
        dir_codes = np.array([], dtype=np.int64)
        n_dir = 0
        rli_acc_f = np.array([], dtype=float)
        rli_err_acc = np.array([], dtype=float)

    sensitivity: dict[str, Any] = {}
    for bl in block_lengths:
        rng = np.random.default_rng(int(seed))
        s1 = np.full(bootstrap_resamples, np.nan, dtype=float)
        s2 = np.full(bootstrap_resamples, np.nan, dtype=float)
        s3 = np.full(bootstrap_resamples, np.nan, dtype=float)
        s4 = np.full(bootstrap_resamples, np.nan, dtype=float)
        s5 = np.full(bootstrap_resamples, np.nan, dtype=float)
        # Use aligned length when all series share the same date index
        n_max = n_h01
        for r in range(bootstrap_resamples):
            if n_max > 0:
                idx = _circular_block_indices(n_max, int(bl), rng)
                s1[r] = float(np.mean(h01_correct[idx] - h01_always_up[idx]))
                if len(rli_m) == n_max:
                    a_i = rli_acc_f[idx]
                    tot_a = float(np.sum(a_i))
                    if tot_a > 0.0:
                        sr = float(np.sum(rli_err_acc[idx]) / tot_a)
                        c_i = ckpt_codes[idx]
                        e_i = rli_err[idx]
                        rc_cnt = np.bincount(c_i, minlength=n_ckpt)
                        rc_err = np.bincount(c_i, weights=e_i, minlength=n_ckpt)
                        rc_k = np.bincount(c_i, weights=a_i, minlength=n_ckpt)
                        rv = rc_k > 0
                        if np.all(rc_cnt[rv] > 0):
                            rc_e = float(
                                np.sum(rc_k[rv] * (rc_err[rv] / rc_cnt[rv])) / tot_a
                            )
                            s2[r] = rc_e - sr
                        d_i = dir_codes[idx]
                        rd_cnt = np.bincount(d_i, minlength=n_dir)
                        rd_err = np.bincount(d_i, weights=e_i, minlength=n_dir)
                        rd_k = np.bincount(d_i, weights=a_i, minlength=n_dir)
                        dv = rd_k > 0
                        if np.all(rd_cnt[dv] > 0):
                            rd_e = float(
                                np.sum(rd_k[dv] * (rd_err[dv] / rd_cnt[dv])) / tot_a
                            )
                            s3[r] = rd_e - sr
                if n_h04 == n_max:
                    s4[r] = float(np.mean(b_base_arr[idx] - b_state_arr[idx]))
                if n_h05 == n_max:
                    s5[r] = float(np.mean(l_mkv[idx] - l_hmm[idx]))

        sensitivity[str(int(bl))] = {
            "H01": _summarize_h(
                s1,
                point_estimate=h01_pt,
                materiality_value=h01_pt,
                materiality_threshold=MATERIALITY_H01_H03,
                n_resamples=bootstrap_resamples,
                sample_ok=h01_ok,
                sample_reason="insufficient_targets_or_folds" if not h01_ok else None,
                identifiable=n_h01 > 0,
            ),
            "H02": _summarize_h(
                s2,
                point_estimate=h02_pt,
                materiality_value=h02_pt,
                materiality_threshold=MATERIALITY_H01_H03,
                n_resamples=bootstrap_resamples,
                sample_ok=h02_ok,
                sample_reason="insufficient_accepted_or_folds" if not h02_ok else None,
                identifiable=n_rli_acc > 0,
            ),
            "H03": _summarize_h(
                s3,
                point_estimate=h03_pt,
                materiality_value=h03_pt,
                materiality_threshold=MATERIALITY_H01_H03,
                n_resamples=bootstrap_resamples,
                sample_ok=h03_ok,
                sample_reason="insufficient_accepted_or_folds" if not h03_ok else None,
                identifiable=bool(ctrl_rli["rd_identifiable"]),
            ),
            "H04": _summarize_h(
                s4,
                point_estimate=h04_pt,
                materiality_value=h04_bss_pt,
                materiality_threshold=MATERIALITY_H04_BSS,
                n_resamples=bootstrap_resamples,
                sample_ok=h04_ok,
                sample_reason="insufficient_targets_or_folds" if not h04_ok else None,
                identifiable=n_h04 > 0 and h04_bss_pt is not None,
            ),
            "H05": _summarize_h(
                s5,
                point_estimate=h05_pt,
                materiality_value=h05_rel_pt,
                materiality_threshold=MATERIALITY_H05_REL_LOGLOSS,
                n_resamples=bootstrap_resamples,
                sample_ok=h05_ok,
                sample_reason="insufficient_targets_or_folds" if not h05_ok else None,
                identifiable=n_h05 > 0 and h05_rel_pt is not None,
            ),
        }

    return {
        "primary_block_length": int(primary_block_length),
        "bootstrap_resamples": int(bootstrap_resamples),
        "seed": int(seed),
        "bonferroni_family_size": N_HYPOTHESES,
        "bonferroni_confidence_level": 0.99,
        "sample_counts": {
            "H01": {"targets": n_h01, "folds": f_h01},
            "H02": {"accepted": n_rli_acc, "folds": f_rli_acc},
            "H03": {"accepted": n_rli_acc, "folds": f_rli_acc},
            "H04": {"targets": n_h04, "folds": f_h04},
            "H05": {"targets": n_h05, "folds": f_h05},
        },
        "rli_coverage_0_8_controls": ctrl_rli,
        "hypotheses": sensitivity[str(int(primary_block_length))],
        "sensitivity_block_lengths": sensitivity,
    }


def _hungarian_js_distance(em_a: np.ndarray, em_b: np.ndarray) -> float:
    k = em_a.shape[0]
    cost = np.zeros((k, k), dtype=float)
    eps = 1e-12
    for i in range(k):
        pa = np.clip(em_a[i], eps, None)
        pa /= pa.sum()
        for j in range(k):
            pb = np.clip(em_b[j], eps, None)
            pb /= pb.sum()
            if np.allclose(pa, pb, atol=1e-12, rtol=1e-12):
                cost[i, j] = 0.0
            else:
                d = float(jensenshannon(pa, pb, base=2.0))
                if not math.isfinite(d) or d < 0.0:
                    raise ValueError(
                        f"Non-finite JS distance for non-identical distributions: {d}"
                    )
                cost[i, j] = d
    row_ind, col_ind = linear_sum_assignment(cost)
    return float(cost[row_ind, col_ind].mean())


def analyze_cross_fold_state_stability(
    fold_models: list[dict[str, Any]],
    *,
    seed: int = DEFAULT_PERMUTATION_SEED,
) -> dict[str, Any]:
    """Analyze Root HMM occupancy, persistence, transition structure, JS+Hungarian matching, and permutation null."""
    if not fold_models:
        return {
            "n_folds": 0,
            "adjacent_fold_js_mean": None,
            "non_overlapping_js_mean": None,
            "permutation_null_js_mean": None,
            "occupancy_summary": [],
            "persistence_summary": [],
            "conditional_returns_summary": [],
        }

    occ = np.stack([fm["occupancy"] for fm in fold_models], axis=0)
    pers = np.stack([np.diag(fm["model"].transition) for fm in fold_models], axis=0)
    ret_m = np.stack([fm["state_returns_mean"] for fm in fold_models], axis=0)
    ret_s = np.stack([fm["state_returns_std"] for fm in fold_models], axis=0)

    # Adjacent fold Hungarian-matched JS distance
    adj_js = [
        _hungarian_js_distance(
            fold_models[i]["model"].emission, fold_models[i + 1]["model"].emission
        )
        for i in range(len(fold_models) - 1)
    ]

    # Non-overlapping training window pairs
    non_ov_js: list[float] = []
    for i in range(len(fold_models)):
        end_i = fold_models[i]["train_end_idx"]
        for j in range(i + 1, len(fold_models)):
            if fold_models[j]["train_start_idx"] >= end_i:
                non_ov_js.append(
                    _hungarian_js_distance(
                        fold_models[i]["model"].emission,
                        fold_models[j]["model"].emission,
                    )
                )
                break

    # Fixed-seed direction permutation null (comparing random column-permuted emissions across adjacent folds)
    rng = np.random.default_rng(int(seed))
    perm_js: list[float] = []
    n_sym = fold_models[0]["model"].n_symbols
    for i in range(len(fold_models) - 1):
        perm = rng.permutation(n_sym)
        perm_js.append(
            _hungarian_js_distance(
                fold_models[i]["model"].emission,
                fold_models[i + 1]["model"].emission[:, perm],
            )
        )

    n_states = occ.shape[1]
    return {
        "n_folds": len(fold_models),
        "adjacent_fold_js_mean": _clean_num(np.mean(adj_js)) if adj_js else None,
        "adjacent_fold_js_std": _clean_num(np.std(adj_js, ddof=1))
        if len(adj_js) > 1
        else None,
        "n_adjacent_pairs": len(adj_js),
        "non_overlapping_js_mean": _clean_num(np.mean(non_ov_js))
        if non_ov_js
        else None,
        "n_non_overlapping_pairs": len(non_ov_js),
        "permutation_null_js_mean": _clean_num(np.mean(perm_js)) if perm_js else None,
        "permutation_seed": int(seed),
        "occupancy_summary": [
            {
                "raw_state_slot": int(s),
                "mean": _clean_num(np.mean(occ[:, s])),
                "std": _clean_num(np.std(occ[:, s], ddof=1)) if len(occ) > 1 else 0.0,
                "min": _clean_num(np.min(occ[:, s])),
                "max": _clean_num(np.max(occ[:, s])),
            }
            for s in range(n_states)
        ],
        "persistence_summary": [
            {
                "raw_state_slot": int(s),
                "mean_self_transition": _clean_num(np.mean(pers[:, s])),
                "std_self_transition": _clean_num(np.std(pers[:, s], ddof=1))
                if len(pers) > 1
                else 0.0,
            }
            for s in range(n_states)
        ],
        "conditional_returns_summary": [
            {
                "raw_state_slot": int(s),
                "mean_of_fold_means": _clean_num(np.nanmean(ret_m[:, s]))
                if np.isfinite(ret_m[:, s]).any()
                else None,
                "mean_of_fold_stds": _clean_num(np.nanmean(ret_s[:, s]))
                if np.isfinite(ret_s[:, s]).any()
                else None,
            }
            for s in range(n_states)
        ],
        "note": (
            "Raw state slot summaries are descriptive only; cross-fold state IDs are "
            "NOT assumed semantically equivalent. JS distance with Hungarian matching "
            "is permutation-invariant and uses training parameters only."
        ),
    }


def _compute_risk_coverage_table(
    predictions: pd.DataFrame,
    policy_decisions: pd.DataFrame,
    period: str,
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    if predictions.empty:
        return pd.DataFrame()
    merged = predictions.merge(
        policy_decisions,
        on=["prediction_id", "fold", "method", "has_valid_direction"],
        how="inner",
    )
    for (method, policy, cb, rb), grp in merged.groupby(
        ["method", "policy", "coverage_bound", "rejection_budget"], sort=True
    ):
        n_eval = len(grp)
        valid = grp[grp["has_valid_direction"].astype(bool)]
        n_valid = len(valid)
        n_abstain = n_eval - n_valid
        acc_mask = (
            valid["accepted"].to_numpy(dtype=bool)
            if n_valid
            else np.array([], dtype=bool)
        )
        n_acc = int(acc_mask.sum())
        if n_valid:
            err = (
                valid["prediction"].to_numpy(dtype=int)
                != valid["actual_direction"].to_numpy(dtype=int)
            ).astype(float)
            accuracy = float(1.0 - err.mean())
            always_up_acc = float(
                (valid["actual_direction"].to_numpy(dtype=int) == 1).mean()
            )
            sel_risk = float(err[acc_mask].mean()) if n_acc > 0 else None
        else:
            accuracy = None
            always_up_acc = None
            sel_risk = None
        ctrl = compute_shmm_random_controls(valid)
        rows.append(
            {
                "period": period,
                "method": str(method),
                "policy": str(policy),
                "coverage_bound": float(cb),
                "rejection_budget": float(rb),
                "evaluated": int(n_eval),
                "valid_direction_count": int(n_valid),
                "algorithm_abstention_count": int(n_abstain),
                "accepted": int(n_acc),
                "actual_coverage_total": float(n_acc / n_eval) if n_eval else None,
                "actual_coverage_valid": float(n_acc / n_valid) if n_valid else None,
                "accuracy_valid": _clean_num(accuracy),
                "always_up_accuracy": _clean_num(always_up_acc),
                "selective_risk": _clean_num(sel_risk),
                "random_coverage_expected_risk": ctrl["random_coverage_expected_risk"],
                "random_direction_expected_risk": ctrl[
                    "random_direction_expected_risk"
                ],
                "training_expected_rejection_rate": _clean_num(
                    grp["training_expected_rejection_rate"].mean()
                ),
                "expected_test_rejection_rate": _clean_num(
                    grp["expected_test_rejection_rate"].mean()
                ),
            }
        )
    return pd.DataFrame.from_records(rows)


def _compute_common_coverage_comparison(rc_df: pd.DataFrame) -> pd.DataFrame:
    """Compare methods by linear interpolation on common-reachable actual coverage points."""
    if rc_df.empty:
        return pd.DataFrame()
    rows: list[dict[str, Any]] = []
    for period, pgrp in rc_df.groupby("period", sort=True):
        curves: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        min_max_cov = 1.0
        max_min_cov = 0.0
        for method, mgrp in pgrp.groupby("method", sort=True):
            sub = mgrp[
                (mgrp["policy"] != "accept_all_valid")
                & mgrp["actual_coverage_valid"].notna()
                & mgrp["selective_risk"].notna()
            ].sort_values("actual_coverage_valid")
            if len(sub) < 2:
                continue
            covs = sub["actual_coverage_valid"].to_numpy(dtype=float)
            risks = sub["selective_risk"].to_numpy(dtype=float)
            curves[str(method)] = (covs, risks)
            min_max_cov = min(min_max_cov, float(covs.max()))
            max_min_cov = max(max_min_cov, float(covs.min()))
        if not curves or max_min_cov > min_max_cov:
            continue
        grid = np.round(np.arange(0.1, 1.01, 0.1), 1)
        common_grid = [float(g) for g in grid if max_min_cov <= g <= min_max_cov]
        for g in common_grid:
            for method, (covs, risks) in sorted(curves.items()):
                interp_risk = float(np.interp(g, covs, risks))
                rows.append(
                    {
                        "period": str(period),
                        "common_coverage": g,
                        "method": method,
                        "interpolated_selective_risk": interp_risk,
                        "common_coverage_min": max_min_cov,
                        "common_coverage_max": min_max_cov,
                    }
                )
    return pd.DataFrame.from_records(rows)


def _runtime_info() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "numpy": importlib.metadata.version("numpy"),
        "pandas": importlib.metadata.version("pandas"),
        "scipy": importlib.metadata.version("scipy"),
        "scikit_learn": importlib.metadata.version("scikit-learn"),
        "selective_prediction": importlib.metadata.version("selective-prediction"),
        "platform": platform.platform(),
    }


def run_shmm_study(
    *,
    prices_path: Path,
    manifest_path: Path,
    member: str,
    instrument: str,
    study_mode: str = "spy_validation",
    price_column: str = "Close",
    sample_start: str = "2007-01-24",
    research_start: str = "2015-01-01",
    research_end: str = "2019-12-31",
    oos_start: str = "2020-01-01",
    end: str = "2026-12-07",
    settings: ShmmSettings = _DEFAULT_SETTINGS,
    coverage_bounds: tuple[float, ...] = DEFAULT_COVERAGE_BOUNDS,
    bootstrap_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    bootstrap_seed: int = DEFAULT_BOOTSTRAP_SEED,
    primary_block_length: int = DEFAULT_PRIMARY_BLOCK_LENGTH,
    block_lengths: tuple[int, ...] = DEFAULT_BLOCK_LENGTHS,
    workers: int = 1,
    checkpoint_dir: Path | None = None,
    output_dir: Path,
) -> dict[str, Any]:
    """Execute a complete verified sHMM study (B2-1B ^GSPC causal or B2-D SPY causal)."""
    import time as _time

    _run_t0 = _time.perf_counter()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    close, provenance = load_prices(prices_path, manifest_path, price_column, member)
    member_sha = _sha256_file(prices_path)
    manifest_sha = _sha256_file(manifest_path)
    exec_fingerprint = _build_execution_fingerprint(
        input_sha256=member_sha,
        manifest_sha256=manifest_sha,
        instrument=instrument,
        member=member,
        price_column=price_column,
        start=sample_start,
        end=end,
        settings=settings,
        coverage_bounds=coverage_bounds,
        h05_hmm_smoothing=DEFAULT_H05_HMM_SMOOTHING,
        h05_markov_alpha=DEFAULT_H05_MARKOV_ALPHA,
    )

    stream = shmm_shared_fit_stream(
        close,
        instrument,
        sample_start,
        end,
        settings,
        coverage_bounds=coverage_bounds,
        workers=workers,
        checkpoint_dir=checkpoint_dir,
        execution_fingerprint=exec_fingerprint,
    )
    preds = stream["predictions"].copy()
    pols = stream["policy_decisions"].copy()
    h04_df = stream["h04_records"].copy()
    h05_df = stream["h05_records"].copy()

    # Label evaluation periods strictly by target_end_date (never resetting folds!)
    if study_mode == "gspc_causal":
        preds["period"] = np.where(preds["is_partial_fold"], "partial_tail", "full")
        h04_df["period"] = "full"
        h05_df["period"] = "full"
        # Align partial tail exclusion for main comparison
        partial_dates = set(preds.loc[preds["is_partial_fold"], "target_end_date"])
        if partial_dates:
            h04_df["period"] = np.where(
                h04_df["target_end_date"].isin(partial_dates), "partial_tail", "full"
            )
            h05_df["period"] = np.where(
                h05_df["target_end_date"].isin(partial_dates), "partial_tail", "full"
            )
        period_defs = {
            "full_complete_folds": preds[~preds["is_partial_fold"]].copy(),
            "full_all_folds": preds.copy(),
        }
        if partial_dates:
            period_defs["partial_tail"] = preds[preds["is_partial_fold"]].copy()
        primary_period = "full_complete_folds"
    else:
        d_str = preds["target_end_date"]
        preds["period"] = np.where(
            d_str <= research_end,
            "research",
            np.where(d_str >= oos_start, "historical_oos", "gap"),
        )
        h04_df["period"] = np.where(
            h04_df["target_end_date"] <= research_end,
            "research",
            np.where(h04_df["target_end_date"] >= oos_start, "historical_oos", "gap"),
        )
        h05_df["period"] = np.where(
            h05_df["target_end_date"] <= research_end,
            "research",
            np.where(h05_df["target_end_date"] >= oos_start, "historical_oos", "gap"),
        )
        period_defs = {
            "research": preds[preds["period"] == "research"].copy(),
            "historical_oos": preds[preds["period"] == "historical_oos"].copy(),
            "full": preds[preds["period"].isin(("research", "historical_oos"))].copy(),
        }
        primary_period = "historical_oos"

    # 1. Decision-only predictions.csv (no future labels/returns!)
    decision_cols = [
        "prediction_id",
        "instrument",
        "fold",
        "is_partial_fold",
        "period",
        "method",
        "decision_date",
        "information_cutoff",
        "feature_end_date",
        "training_cutoff",
        "prediction",
        "has_valid_direction",
        "state_path",
        "state_visit_rate",
        "state_risk",
        "posterior_confidence",
        "confidence",
        "abstention_reason",
    ]
    preds[decision_cols].to_csv(output_dir / "predictions.csv", index=False)

    # 2. Separate outcomes.csv
    outcomes_df = pd.DataFrame(
        {
            "prediction_id": preds["prediction_id"],
            "target_end_date": preds["target_end_date"],
            "label_matured_at": preds["target_end_date"],
            "realized_return": preds["actual"],
            "realized_direction": preds["actual_direction"],
        }
    )
    outcomes_df.to_csv(output_dir / "outcomes.csv", index=False)

    # 3. risk_coverage_metrics.csv
    rc_parts = [
        _compute_risk_coverage_table(p_df, pols, p_name)
        for p_name, p_df in period_defs.items()
        if not p_df.empty
    ]
    rc_df = pd.concat(rc_parts, ignore_index=True) if rc_parts else pd.DataFrame()
    rc_df.to_csv(output_dir / "risk_coverage_metrics.csv", index=False)

    # 4. common_coverage_comparison.csv
    cc_df = _compute_common_coverage_comparison(rc_df)
    cc_df.to_csv(output_dir / "common_coverage_comparison.csv", index=False)

    # 5. fold_diagnostics.csv (explicit canonical column order)
    fold_diag_cols = [
        "fold",
        "train_start_date",
        "training_cutoff",
        "test_start_date",
        "test_end_date",
        "n_test_targets",
        "is_partial_fold",
        "rr_original_abstained",
        "ambiguity_abstained",
        "rr_leaf_count",
        "rr_approx_leaf_count",
    ]
    stream["fold_meta"][fold_diag_cols].to_csv(
        output_dir / "fold_diagnostics.csv", index=False
    )

    # 6. h04_state_risk.json
    h04_out = {
        p_name: evaluate_state_risk_h04(
            h04_df[h04_df["period"].isin(("research", "historical_oos"))]
            if p_name == "full"
            else h04_df[h04_df["period"] == p_name]
            if p_name in ("research", "historical_oos", "partial_tail")
            else h04_df[h04_df["period"] == "full"]
            if p_name == "full_complete_folds"
            else h04_df
        )
        for p_name in period_defs
    }
    (output_dir / "h04_state_risk.json").write_text(
        json.dumps(h04_out, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    # 7. h05_market_state.json
    h05_out = {
        p_name: evaluate_next_direction_h05(
            h05_df[h05_df["period"].isin(("research", "historical_oos"))]
            if p_name == "full"
            else h05_df[h05_df["period"] == p_name]
            if p_name in ("research", "historical_oos", "partial_tail")
            else h05_df[h05_df["period"] == "full"]
            if p_name == "full_complete_folds"
            else h05_df
        )
        for p_name in period_defs
    }
    (output_dir / "h05_market_state.json").write_text(
        json.dumps(h05_out, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    # 8. state_stability.json
    stability_out = analyze_cross_fold_state_stability(
        stream["fold_models"], seed=bootstrap_seed
    )
    (output_dir / "state_stability.json").write_text(
        json.dumps(stability_out, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    # 9. hypotheses.json (primary confirmatory inference + descriptive periods)
    hyp_out: dict[str, Any] = {
        "primary_period": primary_period,
        "periods": {},
    }
    for p_name, p_df in period_defs.items():
        if p_name == "partial_tail":
            continue
        h04_sub = (
            h04_df[h04_df["period"].isin(("research", "historical_oos"))]
            if p_name == "full"
            else h04_df[h04_df["period"] == p_name]
            if p_name in ("research", "historical_oos")
            else h04_df[h04_df["period"] == "full"]
            if p_name == "full_complete_folds"
            else h04_df
        )
        h05_sub = (
            h05_df[h05_df["period"].isin(("research", "historical_oos"))]
            if p_name == "full"
            else h05_df[h05_df["period"] == p_name]
            if p_name in ("research", "historical_oos")
            else h05_df[h05_df["period"] == "full"]
            if p_name == "full_complete_folds"
            else h05_df
        )
        hyp_out["periods"][p_name] = evaluate_shmm_hypotheses(
            p_df,
            pols,
            h04_sub,
            h05_sub,
            bootstrap_resamples=bootstrap_resamples,
            block_lengths=block_lengths,
            primary_block_length=primary_block_length,
            seed=bootstrap_seed,
        )
    (output_dir / "hypotheses.json").write_text(
        json.dumps(hyp_out, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    # 10. run.json provenance
    params_payload = {
        "study_mode": study_mode,
        "instrument": instrument,
        "member": member,
        "price_column": price_column,
        "sample_start": sample_start,
        "research_start": research_start,
        "research_end": research_end,
        "oos_start": oos_start,
        "end": end,
        "paper_specified_parameters": {
            "training_window": settings.training_window,
            "test_window": settings.test_window,
            "hidden_states": settings.hidden_states,
            "observation_length": settings.observation_length,
            "ambiguity_hidden_states": settings.ambiguity_hidden_states,
            "ambiguity_sequence_length": settings.ambiguity_sequence_length,
            "restarts": settings.restarts,
            "rr_visit_bound": settings.rr_visit_bound,
            "coverage_bounds": list(coverage_bounds),
        },
        "implementation_specific_parameters": {
            "max_iter": settings.max_iter,
            "convergence_tolerance": 1e-3,
            "rr_max_refinements": settings.rr_max_refinements,
            "rr_approximation_depth": settings.rr_approximation_depth,
            "seed": settings.seed,
            "zero_return_label_rule": "returns >= 0 -> direction 1 (native sHMM)",
            "h05_hmm_smoothing_epsilon": DEFAULT_H05_HMM_SMOOTHING,
            "h05_markov_laplace_alpha": DEFAULT_H05_MARKOV_ALPHA,
            "bootstrap_resamples": bootstrap_resamples,
            "bootstrap_seed": bootstrap_seed,
            "primary_block_length": primary_block_length,
            "block_lengths": list(block_lengths),
        },
    }
    param_hash = hashlib.sha256(
        json.dumps(params_payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    canonical_file_hashes = {
        name: _sha256_file(output_dir / name) for name in CANONICAL_RESULT_FILES
    }
    canonical_results_sha = _canonical_json_sha256(canonical_file_hashes)
    canonical_doc = {
        "schema_version": 1,
        "canonical_results_sha256": canonical_results_sha,
        "files": canonical_file_hashes,
        "execution_fingerprint": exec_fingerprint,
        "parameter_hash": param_hash,
    }
    (output_dir / "canonical_hashes.json").write_text(
        json.dumps(canonical_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    execution_metadata = {
        "workers": int(workers),
        "checkpoint_used": checkpoint_dir is not None,
        "trained_folds": int(stream["trained_folds"]),
        "checkpoint_cache_hits": int(stream["checkpoint_cache_hits"]),
        "elapsed_seconds": float(_time.perf_counter() - _run_t0),
        "execution_fingerprint": exec_fingerprint,
    }

    run_meta = {
        "classification": "exploration",
        "study_id": "shmm_study",
        "study_mode": study_mode,
        "parameter_hash": param_hash,
        "execution_fingerprint": exec_fingerprint,
        "canonical_results_sha256": canonical_results_sha,
        "provenance": provenance,
        "manifest_file_sha256": manifest_sha,
        "member_sha256": member_sha,
        "methods": list(METHOD_IDS),
        "n_returns": stream["n_returns"],
        "total_folds": stream["total_folds"],
        "n_full_folds": stream["n_full_folds"],
        "n_partial_folds": stream["n_partial_folds"],
        "execution_metadata": execution_metadata,
        "b2_1a_status": "blocked",
        "b2_1a_reason": (
            "Pidan & El-Yaniv (NeurIPS 2011) does not unambiguously specify whether "
            "test-window inference uses causal forward filtering or non-causal "
            "forward-backward smoothing over the future test window W_f; per V0.4 "
            "gate, B2-1A is marked BLOCKED without fabricating an inference procedure."
        ),
        "paper_ambiguities": [
            "Paper reports 30-fold CV alongside 3,000 returns with W_p=2,000 and W_f=50 (which yields 20 full test folds).",
            "Paper test-window inference (forward filtering vs forward-backward smoothing) is ambiguous.",
            "Exact Replication is NOT claimed; Yahoo Finance ^GSPC 1999-01-27..2010-12-31 is not the exact 3,000-return series.",
        ],
        "point_in_time_status": "unverified",
        "historical_oos_is_prospective": False,
        "runtime": _runtime_info(),
        **params_payload,
    }
    (output_dir / "run.json").write_text(
        json.dumps(run_meta, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    # 11. checksums.json
    artifact_files = (
        *CANONICAL_RESULT_FILES,
        "canonical_hashes.json",
        "run.json",
    )
    checksums = {
        "files": {name: _sha256_file(output_dir / name) for name in artifact_files}
    }
    (output_dir / "checksums.json").write_text(
        json.dumps(checksums, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return {
        "output_dir": str(output_dir),
        "parameter_hash": param_hash,
        "execution_fingerprint": exec_fingerprint,
        "canonical_results_sha256": canonical_results_sha,
        "n_returns": stream["n_returns"],
        "n_full_folds": stream["n_full_folds"],
        "n_partial_folds": stream["n_partial_folds"],
        "trained_folds": int(stream["trained_folds"]),
        "checkpoint_cache_hits": int(stream["checkpoint_cache_hits"]),
        "primary_period": primary_period,
        "primary_hypotheses": hyp_out["periods"]
        .get(primary_period, {})
        .get("hypotheses", {}),
    }


def _main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--member", required=True)
    parser.add_argument("--instrument", required=True)
    parser.add_argument(
        "--study-mode",
        choices=("spy_validation", "gspc_causal"),
        default="spy_validation",
    )
    parser.add_argument("--price-column", default="Close")
    parser.add_argument("--sample-start", default="2007-01-24")
    parser.add_argument("--research-start", default="2015-01-01")
    parser.add_argument("--research-end", default="2019-12-31")
    parser.add_argument("--oos-start", default="2020-01-01")
    parser.add_argument("--end", default="2026-12-07")
    parser.add_argument(
        "--bootstrap-resamples", type=int, default=DEFAULT_BOOTSTRAP_RESAMPLES
    )
    parser.add_argument("--bootstrap-seed", type=int, default=DEFAULT_BOOTSTRAP_SEED)
    parser.add_argument(
        "--primary-block-length", type=int, default=DEFAULT_PRIMARY_BLOCK_LENGTH
    )
    parser.add_argument("--seed", type=int, default=2011)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    settings = ShmmSettings(seed=args.seed)
    run_shmm_study(
        prices_path=args.prices,
        manifest_path=args.manifest,
        member=args.member,
        instrument=args.instrument,
        study_mode=args.study_mode,
        price_column=args.price_column,
        sample_start=args.sample_start,
        research_start=args.research_start,
        research_end=args.research_end,
        oos_start=args.oos_start,
        end=args.end,
        settings=settings,
        bootstrap_resamples=args.bootstrap_resamples,
        bootstrap_seed=args.bootstrap_seed,
        primary_block_length=args.primary_block_length,
        output_dir=args.output,
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(_main())
