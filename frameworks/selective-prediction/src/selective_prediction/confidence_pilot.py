"""Research 04 B1 — Confidence Pilot evaluation, controls, bootstrap, and runner."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import platform
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .adapters import confidence_batch, mature_outcomes
from .confidence import confidence_multi_quantile
from .data import load_prices
from .evaluation import SharedPredictionEvaluator, risk_coverage

DEFAULT_CASES: dict[str, float | None] = {
    "C00": None,
    "C01": 0.50,
    "C02": 0.70,
    "C03": 0.80,
    "C04": 0.90,
    "C05": 0.95,
}
PRIMARY_CASE = "C04"
DEFAULT_SEED = 42
DEFAULT_CONTROL_DRAWS = 1000
DEFAULT_CONTROL_SEED = 20261219
DEFAULT_BOOTSTRAP_RESAMPLES = 5000
DEFAULT_BOOTSTRAP_SEED = 20261220
DEFAULT_PRIMARY_BLOCK_LENGTH = 20
DEFAULT_BLOCK_LENGTHS: tuple[int, ...] = (10, 20, 60)
MATERIALITY_THRESHOLD = 0.02
MIN_H01_MATURE_SAMPLES = 500
MIN_H02_H03_ACCEPTED_SAMPLES = 100
MIN_H02_H03_BLOCKS = 10
MAX_INVALID_BOOTSTRAP_RATIO = 0.05


def _clean_num(value: Any) -> float | None:
    if value is None:
        return None
    fval = float(value)
    return fval if math.isfinite(fval) else None


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _aurc_from_sorted(correct: np.ndarray, scores: np.ndarray) -> float | None:
    """Compute Area Under Risk-Coverage curve (ex-post ranking diagnostic)."""
    n = len(correct)
    if n == 0:
        return None
    order = np.argsort(-scores, kind="stable")
    errors = (~correct[order].astype(bool)).astype(float)
    cum_errors = np.cumsum(errors)
    risks = cum_errors / np.arange(1, n + 1, dtype=float)
    return float(np.mean(risks))


def classification_metrics(
    df: pd.DataFrame, *, accepted_col: str = "accepted"
) -> dict[str, Any]:
    """Compute full and selective classification metrics with explicit null safety."""
    n = len(df)
    if n == 0:
        return {
            "evaluated": 0,
            "accepted": 0,
            "rejected": 0,
            "coverage": None,
            "accuracy": None,
            "balanced_accuracy": None,
            "mcc": None,
            "precision": None,
            "selective_risk": None,
            "aurc": None,
            "tp": 0,
            "tn": 0,
            "fp": 0,
            "fn": 0,
        }
    pred = df["prediction"].to_numpy(dtype=int) == 1
    actual_up = df["actual"].to_numpy(dtype=float) > 0
    correct = pred == actual_up
    accepted = df[accepted_col].to_numpy(dtype=bool)
    n_acc = int(accepted.sum())

    tp = int(np.sum(pred & actual_up))
    tn = int(np.sum(~pred & ~actual_up))
    fp = int(np.sum(pred & ~actual_up))
    fn = int(np.sum(~pred & actual_up))

    tpr = tp / (tp + fn) if (tp + fn) > 0 else None
    tnr = tn / (tn + fp) if (tn + fp) > 0 else None
    balanced_accuracy = (
        0.5 * (tpr + tnr) if (tpr is not None and tnr is not None) else None
    )
    mcc_denom_sq = float((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
    mcc = (
        float((tp * tn - fp * fn) / math.sqrt(mcc_denom_sq))
        if mcc_denom_sq > 0
        else None
    )
    precision = float(tp / (tp + fp)) if (tp + fp) > 0 else None
    selective_risk = float(1.0 - np.mean(correct[accepted])) if n_acc > 0 else None
    aurc = (
        _aurc_from_sorted(correct, df["confidence"].to_numpy(dtype=float))
        if "confidence" in df.columns
        else None
    )
    return {
        "evaluated": int(n),
        "accepted": n_acc,
        "rejected": int(n - n_acc),
        "coverage": float(n_acc / n),
        "accuracy": float(np.mean(correct)),
        "balanced_accuracy": _clean_num(balanced_accuracy),
        "mcc": _clean_num(mcc),
        "precision": _clean_num(precision),
        "selective_risk": _clean_num(selective_risk),
        "aurc": _clean_num(aurc),
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
    }


def _analytical_random_expectations(
    df: pd.DataFrame, *, accepted_col: str
) -> dict[str, Any]:
    """Exact stratified analytical expected error rates for Random-Coverage and Random-Direction."""
    if df.empty:
        return {
            "rc_expected_error": None,
            "rd_expected_error": None,
            "total_accepted": 0,
            "n_blocks_with_accepted": 0,
            "rd_identifiable": False,
        }
    accepted = df[accepted_col].to_numpy(dtype=bool)
    total_acc = int(accepted.sum())
    if total_acc == 0:
        return {
            "rc_expected_error": None,
            "rd_expected_error": None,
            "total_accepted": 0,
            "n_blocks_with_accepted": 0,
            "rd_identifiable": False,
        }

    errors = (1 - df["correct"].to_numpy(dtype=int)).astype(float)
    checkpoints = df["checkpoint"].to_numpy()
    preds = df["prediction"].to_numpy(dtype=int)

    # Random-Coverage: stratify by checkpoint block
    rc_num = 0.0
    rd_num = 0.0
    rd_identifiable = True
    blocks_with_acc = 0

    tmp = pd.DataFrame(
        {
            "checkpoint": checkpoints,
            "prediction": preds,
            "error": errors,
            "accepted": accepted,
        }
    )
    for _, blk in tmp.groupby("checkpoint", sort=True):
        k_blk = int(blk["accepted"].sum())
        if k_blk == 0:
            continue
        blocks_with_acc += 1
        rc_num += k_blk * float(blk["error"].mean())
        for _, dgrp in blk.groupby("prediction", sort=True):
            k_dir = int(dgrp["accepted"].sum())
            if k_dir == 0:
                continue
            if len(dgrp) == 0:
                rd_identifiable = False
            else:
                rd_num += k_dir * float(dgrp["error"].mean())

    return {
        "rc_expected_error": float(rc_num / total_acc),
        "rd_expected_error": float(rd_num / total_acc) if rd_identifiable else None,
        "total_accepted": total_acc,
        "n_blocks_with_accepted": blocks_with_acc,
        "rd_identifiable": rd_identifiable,
    }


def _summarize_draws(draws: np.ndarray) -> dict[str, Any]:
    finite = draws[np.isfinite(draws)]
    if len(finite) == 0:
        return {}
    return {
        "mean": float(np.mean(finite)),
        "std": float(np.std(finite, ddof=1)) if len(finite) > 1 else 0.0,
        "min": float(np.min(finite)),
        "p025": float(np.quantile(finite, 0.025)),
        "median": float(np.median(finite)),
        "p975": float(np.quantile(finite, 0.975)),
        "max": float(np.max(finite)),
    }


def compute_random_controls(
    df: pd.DataFrame,
    *,
    accepted_col: str = "accepted",
    n_draws: int = DEFAULT_CONTROL_DRAWS,
    seed: int = DEFAULT_CONTROL_SEED,
) -> dict[str, Any]:
    """Compute analytical expectations and without-replacement draws for both random controls."""
    ana = _analytical_random_expectations(df, accepted_col=accepted_col)
    total_acc = ana["total_accepted"]
    if df.empty or total_acc == 0:
        return {
            "random_coverage": {
                "n_draws": int(n_draws),
                "seed": int(seed),
                "matched_total_accepted": 0,
                "n_blocks_with_accepted": 0,
                "expected_error_rate": None,
                "draw_error_rates_summary": {},
            },
            "random_direction": {
                "n_draws": int(n_draws),
                "seed": int(seed),
                "matched_total_accepted": 0,
                "n_blocks_with_accepted": 0,
                "expected_error_rate": None,
                "identifiable": False,
                "draw_error_rates_summary": {},
                "direction_counts_accepted": {},
                "direction_counts_total": {},
            },
        }

    rng = np.random.default_rng(seed)
    errors = (1 - df["correct"].to_numpy(dtype=int)).astype(float)
    tmp = pd.DataFrame(
        {
            "checkpoint": df["checkpoint"].to_numpy(),
            "prediction": df["prediction"].to_numpy(dtype=int),
            "error": errors,
            "accepted": df[accepted_col].to_numpy(dtype=bool),
        }
    )

    rc_strata: list[tuple[np.ndarray, int]] = []
    rd_strata: list[tuple[np.ndarray, int]] = []
    dir_total: dict[str, int] = {}
    dir_acc: dict[str, int] = {}

    for _, blk in tmp.groupby("checkpoint", sort=True):
        k_blk = int(blk["accepted"].sum())
        if k_blk > 0:
            rc_strata.append((blk["error"].to_numpy(), k_blk))
        for pred_val, dgrp in blk.groupby("prediction", sort=True):
            pkey = str(int(pred_val))
            dir_total[pkey] = dir_total.get(pkey, 0) + len(dgrp)
            k_dir = int(dgrp["accepted"].sum())
            dir_acc[pkey] = dir_acc.get(pkey, 0) + k_dir
            if k_dir > 0:
                rd_strata.append((dgrp["error"].to_numpy(), k_dir))

    # Draw without replacement inside each stratum.
    rc_totals = np.zeros(n_draws, dtype=float)
    for err_arr, k in rc_strata:
        n_s = len(err_arr)
        for d in range(n_draws):
            idx = rng.choice(n_s, size=k, replace=False)
            rc_totals[d] += err_arr[idx].sum()
    rc_rates = rc_totals / float(total_acc)

    rd_totals = np.zeros(n_draws, dtype=float)
    for err_arr, k in rd_strata:
        n_s = len(err_arr)
        for d in range(n_draws):
            idx = rng.choice(n_s, size=k, replace=False)
            rd_totals[d] += err_arr[idx].sum()
    rd_rates = rd_totals / float(total_acc)

    return {
        "random_coverage": {
            "n_draws": int(n_draws),
            "seed": int(seed),
            "matched_total_accepted": int(total_acc),
            "n_blocks_with_accepted": int(ana["n_blocks_with_accepted"]),
            "expected_error_rate": _clean_num(ana["rc_expected_error"]),
            "draw_error_rates_summary": _summarize_draws(rc_rates),
        },
        "random_direction": {
            "n_draws": int(n_draws),
            "seed": int(seed),
            "matched_total_accepted": int(total_acc),
            "n_blocks_with_accepted": int(ana["n_blocks_with_accepted"]),
            "expected_error_rate": _clean_num(ana["rd_expected_error"]),
            "identifiable": bool(ana["rd_identifiable"]),
            "draw_error_rates_summary": _summarize_draws(rd_rates),
            "direction_counts_accepted": dir_acc,
            "direction_counts_total": dir_total,
        },
    }


def _circular_block_indices(
    n: int, block_length: int, rng: np.random.Generator
) -> np.ndarray:
    n_blocks = math.ceil(n / block_length)
    starts = rng.integers(0, n, size=n_blocks)
    offsets = np.arange(block_length)
    idx = (starts[:, None] + offsets[None, :]).ravel()[:n] % n
    return idx


def _point_effects(df: pd.DataFrame, *, accepted_col: str) -> dict[str, Any]:
    n = len(df)
    if n == 0:
        return {
            "h01": None,
            "h02": None,
            "h03": None,
            "model_accuracy": None,
            "always_up_accuracy": None,
            "selective_risk": None,
            "rc_expected_error": None,
            "rd_expected_error": None,
            "total_accepted": 0,
            "n_blocks_with_accepted": 0,
            "rd_identifiable": False,
        }
    correct = df["correct"].to_numpy(dtype=float)
    actual_up = (df["actual"].to_numpy(dtype=float) > 0).astype(float)
    model_acc = float(np.mean(correct))
    always_up_acc = float(np.mean(actual_up))
    h01 = model_acc - always_up_acc

    accepted = df[accepted_col].to_numpy(dtype=bool)
    n_acc = int(accepted.sum())
    sel_risk = float(1.0 - np.mean(correct[accepted])) if n_acc > 0 else None
    ana = _analytical_random_expectations(df, accepted_col=accepted_col)
    rc_exp = ana["rc_expected_error"]
    rd_exp = ana["rd_expected_error"]
    h02 = (rc_exp - sel_risk) if (rc_exp is not None and sel_risk is not None) else None
    h03 = (rd_exp - sel_risk) if (rd_exp is not None and sel_risk is not None) else None
    return {
        "h01": _clean_num(h01),
        "h02": _clean_num(h02),
        "h03": _clean_num(h03),
        "model_accuracy": _clean_num(model_acc),
        "always_up_accuracy": _clean_num(always_up_acc),
        "selective_risk": _clean_num(sel_risk),
        "rc_expected_error": _clean_num(rc_exp),
        "rd_expected_error": _clean_num(rd_exp),
        "total_accepted": int(ana["total_accepted"]),
        "n_blocks_with_accepted": int(ana["n_blocks_with_accepted"]),
        "rd_identifiable": bool(ana["rd_identifiable"]),
    }


def _bootstrap_effects_fast(
    df: pd.DataFrame,
    *,
    accepted_col: str,
    block_length: int,
    n_resamples: int,
    seed: int,
) -> dict[str, Any]:
    """Paired circular moving-block bootstrap over complete daily records."""
    n = len(df)
    if n == 0 or n_resamples <= 0:
        return {
            "block_length": int(block_length),
            "n_resamples": int(n_resamples),
            "h01": {"valid": 0, "invalid": int(n_resamples), "samples": np.array([])},
            "h02": {"valid": 0, "invalid": int(n_resamples), "samples": np.array([])},
            "h03": {"valid": 0, "invalid": int(n_resamples), "samples": np.array([])},
        }

    # Pre-encode checkpoint and checkpoint x direction strata as integer IDs.
    ckpt_codes, ckpt_uniques = pd.factorize(df["checkpoint"], sort=True)
    n_ckpt = len(ckpt_uniques)
    pred = df["prediction"].to_numpy(dtype=int)
    dir_codes = ckpt_codes * 2 + (pred > 0).astype(int)
    n_dir = n_ckpt * 2

    correct = df["correct"].to_numpy(dtype=float)
    error = 1.0 - correct
    actual_up = (df["actual"].to_numpy(dtype=float) > 0).astype(float)
    accepted = df[accepted_col].to_numpy(dtype=float)
    err_acc = error * accepted

    rng = np.random.default_rng(seed)
    h01_arr = np.full(n_resamples, np.nan, dtype=float)
    h02_arr = np.full(n_resamples, np.nan, dtype=float)
    h03_arr = np.full(n_resamples, np.nan, dtype=float)

    for r in range(n_resamples):
        idx = _circular_block_indices(n, block_length, rng)
        h01_arr[r] = float(np.mean(correct[idx]) - np.mean(actual_up[idx]))

        a_idx = accepted[idx]
        total_acc = float(np.sum(a_idx))
        if total_acc <= 0.0:
            continue
        sel_risk = float(np.sum(err_acc[idx]) / total_acc)

        c_idx = ckpt_codes[idx]
        e_idx = error[idx]
        ea_idx = err_acc[idx]

        # Random-Coverage expected error
        rc_cnt = np.bincount(c_idx, minlength=n_ckpt)
        rc_err = np.bincount(c_idx, weights=e_idx, minlength=n_ckpt)
        rc_k = np.bincount(c_idx, weights=a_idx, minlength=n_ckpt)
        rc_valid = rc_k > 0
        if np.all(rc_cnt[rc_valid] > 0):
            rc_exp = float(
                np.sum(rc_k[rc_valid] * (rc_err[rc_valid] / rc_cnt[rc_valid]))
                / total_acc
            )
            h02_arr[r] = rc_exp - sel_risk

        # Random-Direction expected error
        d_idx = dir_codes[idx]
        rd_cnt = np.bincount(d_idx, minlength=n_dir)
        rd_err = np.bincount(d_idx, weights=e_idx, minlength=n_dir)
        rd_k = np.bincount(d_idx, weights=a_idx, minlength=n_dir)
        rd_valid = rd_k > 0
        if np.all(rd_cnt[rd_valid] > 0):
            rd_exp = float(
                np.sum(rd_k[rd_valid] * (rd_err[rd_valid] / rd_cnt[rd_valid]))
                / total_acc
            )
            h03_arr[r] = rd_exp - sel_risk

        _ = ea_idx

    return {
        "block_length": int(block_length),
        "n_resamples": int(n_resamples),
        "h01": h01_arr,
        "h02": h02_arr,
        "h03": h03_arr,
    }


def _summarize_bootstrap_hypothesis(
    samples: np.ndarray,
    *,
    point_estimate: float | None,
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
        # Bonferroni simultaneous two-sided alpha = 0.05 / 3 => [alpha/2, 1-alpha/2]
        half_alpha = (0.05 / 3.0) / 2.0
        ci_bonf = [
            float(np.quantile(finite, half_alpha)),
            float(np.quantile(finite, 1.0 - half_alpha)),
        ]
    else:
        ci_95 = [None, None]
        ci_bonf = [None, None]

    if not identifiable:
        verdict = "inconclusive"
        reason = "unidentifiable_control"
    elif not sample_ok:
        verdict = "inconclusive"
        reason = sample_reason or "insufficient_sample"
    elif invalid_ratio > MAX_INVALID_BOOTSTRAP_RATIO:
        verdict = "inconclusive"
        reason = "excessive_invalid_bootstrap_resamples"
    elif point_estimate is None or ci_bonf[0] is None or ci_bonf[1] is None:
        verdict = "inconclusive"
        reason = "undefined_estimate_or_ci"
    elif ci_bonf[0] > 0.0 and point_estimate >= MATERIALITY_THRESHOLD:
        verdict = "supported"
        reason = "bonferroni_ci_above_zero_and_material"
    elif ci_bonf[1] <= 0.0:
        verdict = "no_positive_evidence"
        reason = "bonferroni_ci_at_or_below_zero"
    else:
        verdict = "inconclusive"
        reason = "ci_crosses_zero_or_below_materiality"

    return {
        "point_estimate": _clean_num(point_estimate),
        "ci_95": [_clean_num(ci_95[0]), _clean_num(ci_95[1])],
        "ci_98_333_bonferroni": [_clean_num(ci_bonf[0]), _clean_num(ci_bonf[1])],
        "valid_resamples": n_valid,
        "invalid_resamples": n_invalid,
        "invalid_resample_ratio": float(invalid_ratio),
        "sample_requirement_met": bool(sample_ok),
        "identifiable": bool(identifiable),
        "materiality_threshold": MATERIALITY_THRESHOLD,
        "verdict": verdict,
        "reason": reason,
    }


def evaluate_hypotheses(
    df: pd.DataFrame,
    *,
    accepted_col: str = "accepted",
    bootstrap_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    block_lengths: tuple[int, ...] = DEFAULT_BLOCK_LENGTHS,
    primary_block_length: int = DEFAULT_PRIMARY_BLOCK_LENGTH,
    seed: int = DEFAULT_BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """Evaluate H01, H02, and H03 with paired circular moving-block bootstrap."""
    pts = _point_effects(df, accepted_col=accepted_col)
    n_mature = len(df)
    n_acc = pts["total_accepted"]
    n_blocks_acc = pts["n_blocks_with_accepted"]

    h01_ok = n_mature >= MIN_H01_MATURE_SAMPLES
    h02_ok = (
        n_acc >= MIN_H02_H03_ACCEPTED_SAMPLES and n_blocks_acc >= MIN_H02_H03_BLOCKS
    )
    h03_ok = h02_ok

    sensitivity: dict[str, Any] = {}
    for bl in block_lengths:
        raw_boot = _bootstrap_effects_fast(
            df,
            accepted_col=accepted_col,
            block_length=int(bl),
            n_resamples=int(bootstrap_resamples),
            seed=int(seed),
        )
        sensitivity[str(int(bl))] = {
            "H01": _summarize_bootstrap_hypothesis(
                raw_boot["h01"],
                point_estimate=pts["h01"],
                n_resamples=bootstrap_resamples,
                sample_ok=h01_ok,
                sample_reason="insufficient_mature_samples" if not h01_ok else None,
                identifiable=n_mature > 0,
            ),
            "H02": _summarize_bootstrap_hypothesis(
                raw_boot["h02"],
                point_estimate=pts["h02"],
                n_resamples=bootstrap_resamples,
                sample_ok=h02_ok,
                sample_reason="insufficient_accepted_samples_or_blocks"
                if not h02_ok
                else None,
                identifiable=n_acc > 0,
            ),
            "H03": _summarize_bootstrap_hypothesis(
                raw_boot["h03"],
                point_estimate=pts["h03"],
                n_resamples=bootstrap_resamples,
                sample_ok=h03_ok,
                sample_reason="insufficient_accepted_samples_or_blocks"
                if not h03_ok
                else None,
                identifiable=bool(pts["rd_identifiable"]),
            ),
        }

    primary_key = str(int(primary_block_length))
    return {
        "primary_block_length": int(primary_block_length),
        "bootstrap_resamples": int(bootstrap_resamples),
        "seed": int(seed),
        "n_mature_samples": int(n_mature),
        "n_accepted": int(n_acc),
        "n_blocks_with_accepted": int(n_blocks_acc),
        "point_summary": pts,
        "hypotheses": sensitivity[primary_key],
        "sensitivity_block_lengths": sensitivity,
    }


def _return_distribution_row(
    period: str, case_id: str, group_name: str, values: pd.Series
) -> dict[str, Any]:
    clean = values.dropna().to_numpy(dtype=float)
    n_missing = int(values.isna().sum())
    if len(clean) == 0:
        return {
            "period": period,
            "case_id": case_id,
            "group": group_name,
            "count": 0,
            "missing": n_missing,
            "mean": None,
            "median": None,
            "std": None,
            "min": None,
            "p05": None,
            "p95": None,
            "max": None,
        }
    return {
        "period": period,
        "case_id": case_id,
        "group": group_name,
        "count": len(clean),
        "missing": n_missing,
        "mean": float(np.mean(clean)),
        "median": float(np.median(clean)),
        "std": float(np.std(clean, ddof=1)) if len(clean) > 1 else 0.0,
        "min": float(np.min(clean)),
        "p05": float(np.quantile(clean, 0.05)),
        "p95": float(np.quantile(clean, 0.95)),
        "max": float(np.max(clean)),
    }


def run_confidence_pilot_study(
    *,
    prices_path: Path,
    manifest_path: Path,
    member: str | None = "etfs/SPY.csv",
    instrument: str = "SPY",
    price_column: str = "Close",
    research_start: str = "2015-01-01",
    research_end: str = "2019-12-31",
    oos_start: str = "2020-01-01",
    end: str = "2026-12-07",
    seed: int = DEFAULT_SEED,
    random_control_draws: int = DEFAULT_CONTROL_DRAWS,
    random_control_seed: int = DEFAULT_CONTROL_SEED,
    bootstrap_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    bootstrap_seed: int = DEFAULT_BOOTSTRAP_SEED,
    block_lengths: tuple[int, ...] = DEFAULT_BLOCK_LENGTHS,
    primary_block_length: int = DEFAULT_PRIMARY_BLOCK_LENGTH,
    cases: dict[str, float | None] | None = None,
    output_dir: Path,
) -> dict[str, Any]:
    """Execute the continuous R04-B1 Confidence Pilot study and write verified outputs."""
    cases = dict(DEFAULT_CASES if cases is None else cases)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    close, provenance = load_prices(prices_path, manifest_path, price_column, member)
    full_df, cal_df = confidence_multi_quantile(
        close,
        instrument,
        research_start,
        end,
        seed=seed,
        quantiles=cases,
    )
    full_df["prediction_id"] = [
        f"confidence:{instrument}:{pd.Timestamp(d).date()}:{i}"
        for i, d in enumerate(full_df["decision_date"])
    ]
    full_df["correct"] = (
        full_df["prediction"].eq(1).eq(full_df["actual"].gt(0))
    ).astype(float)
    full_df.loc[full_df["actual"].isna(), "correct"] = np.nan

    # Assign evaluation window labels.
    d_str = pd.to_datetime(full_df["decision_date"]).dt.strftime("%Y-%m-%d")
    full_df["period"] = np.where(
        d_str <= research_end,
        "research",
        np.where(d_str >= oos_start, "historical_oos", "gap"),
    )

    # 1. Decision-only predictions.csv (no future labels/returns!)
    decision_cols = [
        "prediction_id",
        "instrument",
        "decision_date",
        "target_start",
        "checkpoint",
        "period",
        "prediction",
        "confidence",
        "model",
    ]
    pred_out = full_df[decision_cols].copy()
    pred_out["decision_date"] = pd.to_datetime(pred_out["decision_date"]).dt.strftime(
        "%Y-%m-%d"
    )
    pred_out["target_start"] = pd.to_datetime(pred_out["target_start"]).dt.strftime(
        "%Y-%m-%d"
    )
    pred_out["checkpoint"] = pd.to_datetime(pred_out["checkpoint"]).dt.strftime(
        "%Y-%m-%d"
    )
    pred_out.to_csv(output_dir / "predictions.csv", index=False)

    # 2. Separate outcomes.csv (matured outcomes only, NaN for immature final session).
    out_df = pd.DataFrame(
        {
            "prediction_id": full_df["prediction_id"],
            "target_observed_start": pd.to_datetime(
                full_df["target_start"]
            ).dt.strftime("%Y-%m-%d"),
            "target_observed_end": pd.to_datetime(full_df["target_end"]).dt.strftime(
                "%Y-%m-%d"
            ),
            "label_matured_at": pd.to_datetime(full_df["target_end"]).dt.strftime(
                "%Y-%m-%d"
            ),
            "realized_return": full_df["actual"],
            "realized_direction": np.where(
                full_df["actual"].isna(),
                np.nan,
                np.sign(full_df["actual"].to_numpy(dtype=float)),
            ),
            "correct": full_df["correct"],
        }
    )
    out_df.to_csv(output_dir / "outcomes.csv", index=False)

    # 3. case_decisions.csv
    case_cols = ["prediction_id", "decision_date", "checkpoint", "period"]
    for cid in cases:
        case_cols.extend([f"threshold_{cid}", f"accepted_{cid}"])
    cd_out = full_df[case_cols].copy()
    cd_out["decision_date"] = pd.to_datetime(cd_out["decision_date"]).dt.strftime(
        "%Y-%m-%d"
    )
    cd_out["checkpoint"] = pd.to_datetime(cd_out["checkpoint"]).dt.strftime("%Y-%m-%d")
    cd_out.to_csv(output_dir / "case_decisions.csv", index=False)

    # 4. calibration_scores.csv
    cal_out = cal_df.copy()
    if not cal_out.empty:
        cal_out["checkpoint"] = pd.to_datetime(cal_out["checkpoint"]).dt.strftime(
            "%Y-%m-%d"
        )
        cal_out["calibration_date"] = pd.to_datetime(
            cal_out["calibration_date"]
        ).dt.strftime("%Y-%m-%d")
    cal_out.to_csv(output_dir / "calibration_scores.csv", index=False)

    # Shared contract check for primary case C04 using SharedPredictionEvaluator.
    shared_contract_metrics: dict[str, Any] = {}
    if PRIMARY_CASE in cases:
        legacy_c04 = full_df.rename(
            columns={
                f"threshold_{PRIMARY_CASE}": "threshold",
                f"accepted_{PRIMARY_CASE}": "accepted",
            }
        )
        pbatch = confidence_batch(legacy_c04)
        realized_map = {}
        for p, row in zip(pbatch.predictions, full_df.itertuples(index=False)):
            if pd.notna(row.actual) and pd.notna(row.target_end):
                tend = pd.Timestamp(row.target_end).date()
                realized_val = float(row.actual)
                realized_map[p.prediction_id] = {
                    "target_observed_start": pd.Timestamp(row.target_start).date(),
                    "target_observed_end": tend,
                    "label_matured_at": tend,
                    "realized_return": realized_val,
                    "realized_direction": int(np.sign(realized_val)),
                    "realized_label": 1 if realized_val > 0 else 0,
                    "outcome_available_at": None,
                }
        obatch = mature_outcomes(pbatch, realized_map)
        ev_metrics = SharedPredictionEvaluator().evaluate(pbatch, obatch)
        shared_contract_metrics = {
            m.name: {
                "value": _clean_num(m.value),
                "numerator": _clean_num(m.numerator),
                "denominator": _clean_num(m.denominator),
            }
            for m in ev_metrics.items
            if m.cohort_id in ("mature", "ineligible")
        }

    # Evaluate periods: research, historical_oos, full.
    mature_all = full_df.dropna(subset=["actual"]).copy()
    mature_all["correct"] = mature_all["correct"].astype(int)
    period_frames = {
        "research": mature_all.loc[mature_all["period"] == "research"].copy(),
        "historical_oos": mature_all.loc[
            mature_all["period"] == "historical_oos"
        ].copy(),
        "full": mature_all.copy(),
    }

    case_metric_rows: list[dict[str, Any]] = []
    block_diag_rows: list[dict[str, Any]] = []
    return_dist_rows: list[dict[str, Any]] = []
    risk_cov_payload: dict[str, Any] = {}
    random_controls_payload: dict[str, Any] = {}
    hypotheses_payload: dict[str, Any] = {}

    for pname, pdf in period_frames.items():
        if not pdf.empty:
            rc_curve = risk_coverage(
                pdf["correct"].astype(bool),
                pdf["confidence"].astype(float),
            )
            risk_cov_payload[pname] = rc_curve
        else:
            risk_cov_payload[pname] = []

        random_controls_payload[pname] = {}
        for cid, q in cases.items():
            acc_col = f"accepted_{cid}"
            cm = classification_metrics(pdf, accepted_col=acc_col)
            always_up_acc = (
                float((pdf["actual"].to_numpy(dtype=float) > 0).mean())
                if not pdf.empty
                else None
            )
            case_metric_rows.append(
                {
                    "period": pname,
                    "case_id": cid,
                    "quantile": q,
                    "always_up_accuracy": _clean_num(always_up_acc),
                    "accuracy_vs_always_up": (
                        _clean_num(cm["accuracy"] - always_up_acc)
                        if (cm["accuracy"] is not None and always_up_acc is not None)
                        else None
                    ),
                    **cm,
                }
            )
            # Random controls per period & case.
            random_controls_payload[pname][cid] = compute_random_controls(
                pdf,
                accepted_col=acc_col,
                n_draws=random_control_draws,
                seed=random_control_seed,
            )

            # Return distributions: accepted, rejected, up_pred, non_up_pred.
            if not pdf.empty:
                acc_mask = pdf[acc_col].to_numpy(dtype=bool)
                pred_up = pdf["prediction"].to_numpy(dtype=int) == 1
                return_dist_rows.append(
                    _return_distribution_row(
                        pname, cid, "accepted", pdf.loc[acc_mask, "actual"]
                    )
                )
                return_dist_rows.append(
                    _return_distribution_row(
                        pname, cid, "rejected", pdf.loc[~acc_mask, "actual"]
                    )
                )
                return_dist_rows.append(
                    _return_distribution_row(
                        pname, cid, "pred_up", pdf.loc[pred_up, "actual"]
                    )
                )
                return_dist_rows.append(
                    _return_distribution_row(
                        pname, cid, "pred_non_up", pdf.loc[~pred_up, "actual"]
                    )
                )

                # Block diagnostics for primary case (and C00).
                if cid in ("C00", PRIMARY_CASE):
                    for ckpt, bdf in pdf.groupby("checkpoint", sort=True):
                        bm = classification_metrics(bdf, accepted_col=acc_col)
                        block_diag_rows.append(
                            {
                                "period": pname,
                                "case_id": cid,
                                "checkpoint": pd.Timestamp(ckpt).strftime("%Y-%m-%d"),
                                "evaluated": bm["evaluated"],
                                "accepted": bm["accepted"],
                                "coverage": bm["coverage"],
                                "accuracy": bm["accuracy"],
                                "selective_risk": bm["selective_risk"],
                                "always_up_accuracy": _clean_num(
                                    (bdf["actual"].to_numpy(dtype=float) > 0).mean()
                                ),
                            }
                        )

        # Primary hypotheses evaluated on C04 (or first non-None case fallback).
        target_case = PRIMARY_CASE if PRIMARY_CASE in cases else next(iter(cases))
        hypotheses_payload[pname] = {
            "primary_case": target_case,
            "is_primary_inference_period": pname == "historical_oos",
            **evaluate_hypotheses(
                pdf,
                accepted_col=f"accepted_{target_case}",
                bootstrap_resamples=bootstrap_resamples,
                block_lengths=block_lengths,
                primary_block_length=primary_block_length,
                seed=bootstrap_seed,
            ),
        }

    pd.DataFrame(case_metric_rows).to_csv(output_dir / "case_metrics.csv", index=False)
    pd.DataFrame(block_diag_rows).to_csv(
        output_dir / "block_diagnostics.csv", index=False
    )
    pd.DataFrame(return_dist_rows).to_csv(
        output_dir / "return_distributions.csv", index=False
    )
    (output_dir / "risk_coverage.json").write_text(
        json.dumps(risk_cov_payload, indent=2, sort_keys=True), encoding="utf-8"
    )
    (output_dir / "random_controls.json").write_text(
        json.dumps(random_controls_payload, indent=2, sort_keys=True), encoding="utf-8"
    )
    (output_dir / "hypotheses.json").write_text(
        json.dumps(hypotheses_payload, indent=2, sort_keys=True), encoding="utf-8"
    )

    params = {
        "instrument": instrument,
        "price_column": price_column,
        "research_start": research_start,
        "research_end": research_end,
        "oos_start": oos_start,
        "end": end,
        "seed": seed,
        "cases": cases,
        "primary_case": PRIMARY_CASE,
        "random_control_draws": random_control_draws,
        "random_control_seed": random_control_seed,
        "bootstrap_resamples": bootstrap_resamples,
        "bootstrap_seed": bootstrap_seed,
        "block_lengths": list(block_lengths),
        "primary_block_length": primary_block_length,
        "materiality_threshold": MATERIALITY_THRESHOLD,
        "min_h01_mature_samples": MIN_H01_MATURE_SAMPLES,
        "min_h02_h03_accepted_samples": MIN_H02_H03_ACCEPTED_SAMPLES,
        "min_h02_h03_blocks": MIN_H02_H03_BLOCKS,
    }
    param_hash = hashlib.sha256(
        json.dumps(params, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    run_meta = {
        "study": "research_04_b1_confidence_pilot",
        "classification": "exploration",
        "point_in_time": provenance.get("point_in_time", "unverified"),
        "historical_oos_is_prospective": False,
        "price_column": price_column,
        "price_adjustment_disclosure": (
            "Yahoo Finance Close is split-adjusted, non-dividend-adjusted (not total return). "
            "Prediction returns are diagnostic labels, not executable strategy returns."
        ),
        "parameter_hash": param_hash,
        "parameters": params,
        "provenance": provenance,
        "counts": {
            "total_decisions": len(full_df),
            "immature_decisions_excluded": int(full_df["actual"].isna().sum()),
            "research_mature": len(period_frames["research"]),
            "historical_oos_mature": len(period_frames["historical_oos"]),
            "full_mature": len(period_frames["full"]),
        },
        "shared_contract_c04_full": shared_contract_metrics,
        "environment": {
            "python": sys.version,
            "platform": platform.platform(),
            "selective_prediction_version": importlib.metadata.version(
                "selective-prediction"
            ),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scikit_learn": importlib.metadata.version("scikit-learn"),
        },
    }
    (output_dir / "run.json").write_text(
        json.dumps(run_meta, indent=2, sort_keys=True), encoding="utf-8"
    )

    artifact_files = [
        "predictions.csv",
        "outcomes.csv",
        "case_decisions.csv",
        "calibration_scores.csv",
        "case_metrics.csv",
        "block_diagnostics.csv",
        "return_distributions.csv",
        "risk_coverage.json",
        "random_controls.json",
        "hypotheses.json",
        "run.json",
    ]
    checksums = {name: _sha256_file(output_dir / name) for name in artifact_files}
    (output_dir / "checksums.json").write_text(
        json.dumps(checksums, indent=2, sort_keys=True), encoding="utf-8"
    )
    return {
        "parameter_hash": param_hash,
        "counts": run_meta["counts"],
        "historical_oos_hypotheses": hypotheses_payload["historical_oos"]["hypotheses"],
        "checksums": checksums,
    }
