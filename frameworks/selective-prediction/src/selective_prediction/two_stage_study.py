"""Research 04 B4 Two-Stage Incremental Value Study runner and statistics."""

from __future__ import annotations

import copy
import hashlib
import importlib.metadata
import json
import math
import platform
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier

from .two_stage import (
    apply_reliability_threshold,
    build_split_plan,
    build_windows,
    calibrate_direction_thresholds,
    classify_directions,
    resolve_primary_source,
    select_reliability_threshold,
)

COMPARISON_METHODS: tuple[str, ...] = ("A", "B", "C", "D", "E", "F", "G1", "G2", "G3")
M2_VARIANT_MAP: dict[str, str] = {
    "G1": "baseline",
    "G2": "revin",
    "G3": "revin_learned_pe",
}
EXPOST_COVERAGES: tuple[float, ...] = (0.05, 0.10, 0.20, 0.30, 0.40, 0.50, 0.75, 1.00)
BLOCK_LENGTHS: tuple[int, ...] = (7, 14, 21, 30)
HYPOTHESIS_SEED_OFFSETS: dict[str, int] = {
    "H01": 0,
    "H02": 100,
    "H03": 200,
    "H04_vs_C": 300,
    "H04_vs_D": 400,
    "H04_vs_F": 500,
    "H05": 600,
}
DEFAULT_MODEL_ID = "amazon/chronos-t5-tiny"
DEFAULT_MODEL_REVISION = "29d808298f1a62493e7b9a5e08529d0d930fa189"
DEFAULT_INFERENCE_BATCH_SIZE = 64  # D16 approved default; no silent fallback to 16.
DEFAULT_M2_CONFIG: dict[str, Any] = {
    "conv_channels": 64,
    "conv_kernel_size": 5,
    "transformer_layers": 2,
    "attention_heads": 4,
    "dropout": 0.10,
    "hidden_dim": 128,
    "batch_size": 64,
    "learning_rate": 0.0003,
    "weight_decay": 0.01,
    "epochs": 60,
    "patience": 8,
}
CANONICAL_FILES: tuple[str, ...] = (
    "predictions.csv",
    "outcomes.csv",
    "risk_coverage_metrics.csv",
    "causal_selection_metrics.csv",
    "economic_diagnostics.csv",
    "hypotheses.json",
    "fold_diagnostics.csv",
)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, indent=2, allow_nan=False) + "\n"


def _dist_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _finite_or_none(value: Any) -> float | None:
    if value is None:
        return None
    f = float(value)
    return f if math.isfinite(f) else None


def windows_content_sha256(windows: np.ndarray) -> str:
    """Hash exact float32 window contents and order (R13 cache identity)."""
    arr = np.ascontiguousarray(windows, dtype=np.float32)
    h = hashlib.sha256()
    h.update(str(arr.shape).encode("utf-8"))
    h.update(arr.tobytes())
    return h.hexdigest()


def validate_m1_cache_metadata(npz_data: Any, expected: dict[str, Any]) -> None:
    """Strictly verify full M1 cache identity (R13); reject any mismatch."""
    for key, exp_val in expected.items():
        field = f"meta_{key}"
        if field not in npz_data:
            raise ValueError(f"M1 cache missing required metadata key: {key}")
        actual_raw = npz_data[field].item()
        actual_str = str(actual_raw)
        exp_str = str(exp_val)
        if actual_str != exp_str:
            raise ValueError(
                f"M1 cache mismatch on {key}: expected {exp_str!r}, got {actual_str!r}"
            )


def predictive_interval_score(endpoints: np.ndarray, decision_close: float) -> float:
    """Paper Sec 5.4 (R01 approved): -(q0.9 - q0.1) / decision_close."""
    pts = np.asarray(endpoints, dtype=np.float64)
    if decision_close <= 0 or not math.isfinite(decision_close):
        raise ValueError("decision_close must be finite and positive")
    if pts.size == 0 or not np.isfinite(pts).all():
        raise ValueError("endpoints must be nonempty and finite")
    q90 = float(np.quantile(pts, 0.9))
    q10 = float(np.quantile(pts, 0.1))
    return -(q90 - q10) / float(decision_close)


def negative_trailing_volatility(close: pd.Series, window: int = 20) -> pd.Series:
    """Negative trailing sample volatility (ddof=1) of daily returns."""
    if window < 2:
        raise ValueError("volatility window must be >= 2")
    rets = pd.to_numeric(close, errors="coerce").pct_change()
    return -rets.rolling(window=window, min_periods=window).std(ddof=1)


def expost_coverage_curve(
    scores: np.ndarray,
    correct: np.ndarray,
    date_keys: np.ndarray,
    coverages: tuple[float, ...] = EXPOST_COVERAGES,
) -> list[dict[str, Any]]:
    """Ex-post ranked risk-coverage curve using floor(c*N) and stable date tie-break."""
    sc = np.asarray(scores, dtype=np.float64)
    ok = np.asarray(correct, dtype=bool)
    dt = np.asarray(date_keys)
    n = len(sc)
    valid_mask = np.isfinite(sc)
    order_indices = np.flatnonzero(valid_mask)
    if len(order_indices):
        sort_keys = np.lexsort((dt[order_indices], -sc[order_indices]))
        ranked = order_indices[sort_keys]
    else:
        ranked = np.empty(0, dtype=np.int64)
    rows: list[dict[str, Any]] = []
    for c in coverages:
        k = math.floor(float(c) * n)
        k = min(k, len(ranked))
        if k == 0:
            rows.append(
                {
                    "coverage_target": float(c),
                    "denominator": n,
                    "accepted": 0,
                    "realized_coverage": 0.0 if n > 0 else None,
                    "correct_count": 0,
                    "selective_risk": None,
                }
            )
        else:
            sel = ranked[:k]
            correct_cnt = int(ok[sel].sum())
            rows.append(
                {
                    "coverage_target": float(c),
                    "denominator": n,
                    "accepted": k,
                    "realized_coverage": float(k / n) if n > 0 else None,
                    "correct_count": correct_cnt,
                    "selective_risk": float(1.0 - correct_cnt / k),
                }
            )
    return rows


def matched_random_baseline_expected(
    correct: np.ndarray,
    accepted_k: int,
    *,
    n_draws: int = 1000,
    seed: int = 20261219,
) -> dict[str, Any]:
    """Per-fold, per-direction uniform random baseline matching accepted_k (R08)."""
    ok = np.asarray(correct, dtype=np.float64)
    n = len(ok)
    if n == 0 or accepted_k <= 0:
        return {
            "pool_size": n,
            "accepted_k": max(0, accepted_k),
            "n_draws": n_draws,
            "analytical_expected_rate": None,
            "empirical_mean_rate": None,
            "empirical_std_rate": None,
        }
    k = min(accepted_k, n)
    rng = np.random.default_rng(seed)
    draws = np.empty(n_draws, dtype=np.float64)
    for i in range(n_draws):
        idx = rng.choice(n, size=k, replace=False)
        draws[i] = float(ok[idx].mean())
    return {
        "pool_size": n,
        "accepted_k": k,
        "n_draws": n_draws,
        "analytical_expected_rate": float(ok.mean()),
        "empirical_mean_rate": float(draws.mean()),
        "empirical_std_rate": float(draws.std(ddof=1)) if n_draws > 1 else 0.0,
    }


def build_e3_annual_folds(
    dates: pd.DatetimeIndex,
    *,
    lookback: int = 90,
    horizon: int = 7,
    years: tuple[int, ...] = tuple(range(2015, 2027)),
) -> list[dict[str, Any]]:
    """Build non-overlapping annual E3 folds with strict purging (50/10/28/6/6)."""
    idx_dates = pd.DatetimeIndex(dates)
    n_total = len(idx_dates)
    all_dec = np.arange(lookback - 1, n_total - horizon, dtype=np.int64)
    all_tgt = all_dec + horizon
    folds: list[dict[str, Any]] = []
    for yr in years:
        yr_start = int(idx_dates.searchsorted(pd.Timestamp(f"{yr}-01-01"), side="left"))
        yr_end = (
            int(idx_dates.searchsorted(pd.Timestamp(f"{yr + 1}-01-01"), side="left"))
            if yr < max(years)
            else n_total
        )
        if yr_start < lookback + horizon or yr_end <= yr_start:
            continue
        m1_tr_e = math.floor(yr_start * 0.50)
        m1_va_e = m1_tr_e + math.floor(yr_start * 0.10)
        m2_tr_e = m1_va_e + math.floor(yr_start * 0.28)
        m2_mv_e = m2_tr_e + math.floor(yr_start * 0.06)
        m2_th_e = yr_start  # absorbs remainder
        boundaries = {
            "m1_training_end": m1_tr_e,
            "m1_validation_end": m1_va_e,
            "m2_training_end": m2_tr_e,
            "m2_model_validation_end": m2_mv_e,
            "m2_threshold_validation_end": m2_th_e,
            "final_test_end": yr_end,
        }
        intervals = {
            "m1_training": (0, m1_tr_e, "m1_training_end"),
            "m1_validation": (m1_tr_e, m1_va_e, "m1_validation_end"),
            "m2_training": (m1_va_e, m2_tr_e, "m2_training_end"),
            "m2_model_validation": (m2_tr_e, m2_mv_e, "m2_model_validation_end"),
            "m2_threshold_validation": (
                m2_mv_e,
                m2_th_e,
                "m2_threshold_validation_end",
            ),
            "final_test": (yr_start, yr_end, "final_test_end"),
        }
        stage_indices: dict[str, np.ndarray] = {}
        for name, (start, end, mat_key) in intervals.items():
            in_stage = (all_dec >= start) & (all_dec < end)
            if name == "final_test":
                matured = all_tgt < n_total
            else:
                matured = all_tgt < boundaries[mat_key]
            stage_indices[name] = np.flatnonzero(in_stage & matured)
        folds.append(
            {
                "fold_id": str(yr),
                "year": yr,
                "boundaries": boundaries,
                "indices": stage_indices,
                "decision_indices": all_dec,
                "target_indices": all_tgt,
            }
        )
    return folds


def _circular_within_fold_indices(
    fold_positions: list[np.ndarray],
    block_length: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """Sample circular moving-block indices strictly inside each fold (R07)."""
    sampled: list[np.ndarray] = []
    for pos in fold_positions:
        m = len(pos)
        if m == 0:
            continue
        blk = min(block_length, m)
        n_blocks = math.ceil(m / blk)
        starts = rng.integers(0, m, size=n_blocks)
        rel = np.concatenate([(s + np.arange(blk)) % m for s in starts])[:m]
        sampled.append(pos[rel])
    return np.concatenate(sampled) if sampled else np.empty(0, dtype=np.int64)


def _classify_ci(
    lo: float | None,
    hi: float | None,
    valid_reps: int,
    n_resamples: int,
) -> tuple[str, str | None, float]:
    invalid_prop = 1.0 - (valid_reps / n_resamples) if n_resamples > 0 else 1.0
    if invalid_prop > 0.05 or lo is None or hi is None:
        return "inconclusive", "insufficient_valid_replicates", float(invalid_prop)
    if lo > 0.0:
        return "positive_evidence", None, float(invalid_prop)
    if hi <= 0.0:
        return "no_positive_evidence", None, float(invalid_prop)
    return "inconclusive", None, float(invalid_prop)


def paired_within_fold_block_bootstrap(
    diffs: np.ndarray,
    fold_ids: np.ndarray,
    *,
    block_length: int = 7,
    n_resamples: int = 5000,
    seed: int = 20261221,
    alpha: float = 0.05 / 7.0,
    min_accepted: int = 30,
) -> dict[str, Any]:
    """Paired circular moving-block bootstrap over a common chronological index."""
    x = np.asarray(diffs, dtype=np.float64)
    f = np.asarray(fold_ids)
    ci_level = 1.0 - alpha
    finite_mask = np.isfinite(x)
    valid_n = int(finite_mask.sum())
    if valid_n == 0:
        return {
            "point_estimate": None,
            "ci_low": None,
            "ci_high": None,
            "ci_level": ci_level,
            "n_obs": 0,
            "block_length": block_length,
            "n_resamples": n_resamples,
            "valid_replicates": 0,
            "invalid_proportion": 1.0,
            "status": "inconclusive",
            "reason": "empty_or_nonfinite_sample",
        }
    point = float(np.mean(x[finite_mask]))
    if valid_n < min_accepted:
        return {
            "point_estimate": point,
            "ci_low": None,
            "ci_high": None,
            "ci_level": ci_level,
            "n_obs": valid_n,
            "block_length": block_length,
            "n_resamples": n_resamples,
            "valid_replicates": 0,
            "invalid_proportion": 0.0,
            "status": "inconclusive",
            "reason": f"accepted_count_below_{min_accepted}",
        }
    rng = np.random.default_rng(seed)
    unique_folds = list(dict.fromkeys(f.tolist()))
    fold_positions = [np.flatnonzero(f == fid) for fid in unique_folds]
    boot_vals = np.empty(n_resamples, dtype=np.float64)
    valid_reps = 0
    for b in range(n_resamples):
        idx = _circular_within_fold_indices(fold_positions, block_length, rng)
        sub = x[idx]
        fin = np.isfinite(sub)
        if fin.any():
            boot_vals[b] = float(sub[fin].mean())
            valid_reps += 1
        else:
            boot_vals[b] = np.nan
    good = boot_vals[np.isfinite(boot_vals)]
    if len(good) == 0:
        lo, hi = None, None
    else:
        lo = float(np.quantile(good, alpha / 2.0))
        hi = float(np.quantile(good, 1.0 - alpha / 2.0))
    status, reason, invalid_prop = _classify_ci(lo, hi, len(good), n_resamples)
    return {
        "point_estimate": point,
        "ci_low": lo if reason is None else None,
        "ci_high": hi if reason is None else None,
        "ci_level": ci_level,
        "n_obs": valid_n,
        "block_length": block_length,
        "n_resamples": n_resamples,
        "valid_replicates": len(good),
        "invalid_proportion": invalid_prop,
        "status": status,
        "reason": reason,
    }


def paired_selective_risk_improvement_bootstrap(
    correct: np.ndarray,
    mask_a: np.ndarray,
    mask_b: np.ndarray,
    fold_ids: np.ndarray,
    *,
    block_length: int = 7,
    n_resamples: int = 5000,
    seed: int = 20261221,
    alpha: float = 0.05 / 7.0,
    min_accepted: int = 30,
    expected_rate_b: np.ndarray | None = None,
) -> dict[str, Any]:
    """R05 + R07: Exact paired selective risk improvement (Risk_B - Risk_A = Rate_A - Rate_B).

    Resamples the FULL common chronological trading-day index strictly within each fold,
    applying identical indices to both methods and recomputing each method's own
    `correct_count / accepted_count` denominator inside every replicate.
    """
    corr = np.asarray(correct, dtype=np.float64)
    ma = np.asarray(mask_a, dtype=bool)
    mb = np.asarray(mask_b, dtype=bool)
    f = np.asarray(fold_ids)
    ci_level = 1.0 - alpha
    n_a = int(ma.sum())
    n_b = int(mb.sum())
    rate_a = float(corr[ma].mean()) if n_a > 0 else None
    if expected_rate_b is not None:
        exp_b = np.asarray(expected_rate_b, dtype=np.float64)
        valid_b = np.isfinite(exp_b) & mb
        n_b = int(valid_b.sum())
        rate_b = float(exp_b[valid_b].mean()) if n_b > 0 else None
    else:
        exp_b = None
        rate_b = float(corr[mb].mean()) if n_b > 0 else None
    point = (rate_a - rate_b) if (rate_a is not None and rate_b is not None) else None
    if point is None or n_a < min_accepted or n_b < min_accepted:
        return {
            "point_estimate": point,
            "rate_a": rate_a,
            "rate_b": rate_b,
            "n_accepted_a": n_a,
            "n_accepted_b": n_b,
            "ci_low": None,
            "ci_high": None,
            "ci_level": ci_level,
            "block_length": block_length,
            "n_resamples": n_resamples,
            "valid_replicates": 0,
            "invalid_proportion": 0.0 if point is not None else 1.0,
            "status": "inconclusive",
            "reason": (
                "zero_acceptance"
                if point is None
                else f"accepted_count_below_{min_accepted}"
            ),
        }
    rng = np.random.default_rng(seed)
    unique_folds = list(dict.fromkeys(f.tolist()))
    fold_positions = [np.flatnonzero(f == fid) for fid in unique_folds]
    boot_diffs = np.full(n_resamples, np.nan, dtype=np.float64)
    for b in range(n_resamples):
        idx = _circular_within_fold_indices(fold_positions, block_length, rng)
        ma_b = ma[idx]
        mb_b = mb[idx]
        den_a = int(ma_b.sum())
        if exp_b is not None:
            vb = np.isfinite(exp_b[idx]) & mb_b
            den_b = int(vb.sum())
            if den_a > 0 and den_b > 0:
                boot_diffs[b] = float(corr[idx][ma_b].mean() - exp_b[idx][vb].mean())
        else:
            den_b = int(mb_b.sum())
            if den_a > 0 and den_b > 0:
                boot_diffs[b] = float(corr[idx][ma_b].mean() - corr[idx][mb_b].mean())
    good = boot_diffs[np.isfinite(boot_diffs)]
    if len(good) == 0:
        lo, hi = None, None
    else:
        lo = float(np.quantile(good, alpha / 2.0))
        hi = float(np.quantile(good, 1.0 - alpha / 2.0))
    status, reason, invalid_prop = _classify_ci(lo, hi, len(good), n_resamples)
    return {
        "point_estimate": point,
        "rate_a": rate_a,
        "rate_b": rate_b,
        "n_accepted_a": n_a,
        "n_accepted_b": n_b,
        "ci_low": lo if reason is None else None,
        "ci_high": hi if reason is None else None,
        "ci_level": ci_level,
        "block_length": block_length,
        "n_resamples": n_resamples,
        "valid_replicates": len(good),
        "invalid_proportion": invalid_prop,
        "status": status,
        "reason": reason,
    }


def _compounded_ann_twr(rets: np.ndarray, years: float) -> float | None:
    if len(rets) == 0 or years <= 0:
        return None
    gross = float(np.prod(1.0 + rets))
    if gross <= 0 or not math.isfinite(gross):
        return None
    return float(gross ** (1.0 / years) - 1.0)


def paired_annualized_twr_diff_bootstrap(
    rets_g3: np.ndarray,
    rets_a: np.ndarray,
    fold_ids: np.ndarray,
    *,
    years: float,
    block_length: int = 7,
    n_resamples: int = 5000,
    seed: int = 20261221,
    alpha: float = 0.05 / 7.0,
    min_obs: int = 30,
) -> dict[str, Any]:
    """R06: Compounded annualized TWR difference inside paired within-fold bootstrap."""
    rg = np.asarray(rets_g3, dtype=np.float64)
    ra = np.asarray(rets_a, dtype=np.float64)
    f = np.asarray(fold_ids)
    ci_level = 1.0 - alpha
    twr_g = _compounded_ann_twr(rg, years)
    twr_a = _compounded_ann_twr(ra, years)
    point = (twr_g - twr_a) if (twr_g is not None and twr_a is not None) else None
    if point is None or len(rg) < min_obs or len(rg) != len(ra):
        return {
            "point_estimate": point,
            "annualized_twr_g3": twr_g,
            "annualized_twr_a": twr_a,
            "n_obs": len(rg),
            "years": years,
            "ci_low": None,
            "ci_high": None,
            "ci_level": ci_level,
            "block_length": block_length,
            "n_resamples": n_resamples,
            "valid_replicates": 0,
            "invalid_proportion": 0.0 if point is not None else 1.0,
            "status": "inconclusive",
            "reason": "insufficient_observations_or_invalid_twr",
        }
    rng = np.random.default_rng(seed)
    unique_folds = list(dict.fromkeys(f.tolist()))
    fold_positions = [np.flatnonzero(f == fid) for fid in unique_folds]
    boot_diffs = np.full(n_resamples, np.nan, dtype=np.float64)
    for b in range(n_resamples):
        idx = _circular_within_fold_indices(fold_positions, block_length, rng)
        bg = _compounded_ann_twr(rg[idx], years)
        ba = _compounded_ann_twr(ra[idx], years)
        if bg is not None and ba is not None:
            boot_diffs[b] = bg - ba
    good = boot_diffs[np.isfinite(boot_diffs)]
    if len(good) == 0:
        lo, hi = None, None
    else:
        lo = float(np.quantile(good, alpha / 2.0))
        hi = float(np.quantile(good, 1.0 - alpha / 2.0))
    status, reason, invalid_prop = _classify_ci(lo, hi, len(good), n_resamples)
    return {
        "point_estimate": point,
        "annualized_twr_g3": twr_g,
        "annualized_twr_a": twr_a,
        "n_obs": len(rg),
        "years": years,
        "ci_low": lo if reason is None else None,
        "ci_high": hi if reason is None else None,
        "ci_level": ci_level,
        "block_length": block_length,
        "n_resamples": n_resamples,
        "valid_replicates": len(good),
        "invalid_proportion": invalid_prop,
        "status": status,
        "reason": reason,
    }


def simulate_fixed_exposure_1x_0x(
    ohlc: pd.DataFrame,
    signals: pd.Series,
    *,
    cost_bps: float = 10.0,
    initial_capital: float = 100_000.0,
) -> dict[str, Any]:
    """Causal 1x/0x next-open economic diagnostic with cash dividends and costs.

    Yahoo Finance Close/Open are already split-adjusted (verified on QQQ 2000-03-20
    and VOO 2013-10-24), so shares are NOT multiplied by Stock Splits (no double-count).
    Signal on close of session t:
      - -1 (accepted DOWN) -> target exposure 0.0 at open of t+1
      - +1 (accepted UP), 0 (rejected or non-candidate) -> target exposure 1.0 at open of t+1
    Daily new signal overrides previous (no 7-day stacking).
    """
    df = ohlc.sort_index()
    idx = df.index
    opens = pd.to_numeric(df["Open"], errors="raise").to_numpy(dtype=np.float64)
    closes = pd.to_numeric(df["Close"], errors="raise").to_numpy(dtype=np.float64)
    divs = (
        pd.to_numeric(df["Dividends"], errors="coerce")
        .fillna(0.0)
        .to_numpy(dtype=np.float64)
        if "Dividends" in df.columns
        else np.zeros(len(df), dtype=np.float64)
    )
    sig = signals.reindex(idx).fillna(0).to_numpy(dtype=np.int8)
    fee_rate = float(cost_bps) / 10_000.0
    n = len(df)
    if n < 2:
        return {
            "annualized_twr": None,
            "cumulative_twr": None,
            "max_drawdown": None,
            "avg_exposure": None,
            "turnover": 0.0,
            "total_cost": 0.0,
            "trades": 0,
            "daily_returns": np.empty(0, dtype=np.float64),
            "dates": pd.DatetimeIndex([]),
            "equity_curve": np.empty(0, dtype=np.float64),
        }
    shares = initial_capital / closes[0]
    cash = 0.0
    equity_curve = np.empty(n, dtype=np.float64)
    exposures = np.empty(n, dtype=np.float64)
    trade_flags = np.zeros(n, dtype=np.int64)
    cost_arr = np.zeros(n, dtype=np.float64)
    traded_arr = np.zeros(n, dtype=np.float64)
    equity_curve[0] = initial_capital
    exposures[0] = 1.0
    for t in range(1, n):
        if divs[t] > 0.0 and shares > 0.0:
            cash += shares * divs[t]
        target_exp = 0.0 if sig[t - 1] == -1 else 1.0
        eq_open = shares * opens[t] + cash
        target_val = eq_open * target_exp
        cur_val = shares * opens[t]
        delta_val = target_val - cur_val
        if abs(delta_val) > 1e-8 * eq_open:
            traded = abs(delta_val)
            cost = traded * fee_rate
            if delta_val > 0:
                buy_val = (
                    max(0.0, cash / (1.0 + fee_rate))
                    if fee_rate > 0
                    else max(0.0, cash)
                )
                cost = buy_val * fee_rate
                shares += buy_val / opens[t]
                cash -= buy_val + cost
                traded_arr[t] = buy_val
            else:
                sell_val = cur_val - target_val
                shares -= sell_val / opens[t]
                cash += sell_val - cost
                traded_arr[t] = sell_val
            cost_arr[t] = cost
            trade_flags[t] = 1
        eq_close = shares * closes[t] + cash
        equity_curve[t] = eq_close
        exposures[t] = (shares * closes[t] / eq_close) if eq_close > 0 else 0.0
    daily_rets = np.diff(equity_curve) / equity_curve[:-1]
    cum_twr = float(equity_curve[-1] / equity_curve[0] - 1.0)
    years = max((idx[-1] - idx[0]).days / 365.25, 1e-6)
    ann_twr = _compounded_ann_twr(daily_rets, years)
    peaks = np.maximum.accumulate(equity_curve)
    mdd = float(np.min(equity_curve / peaks - 1.0))
    return {
        "annualized_twr": ann_twr,
        "cumulative_twr": cum_twr,
        "max_drawdown": mdd,
        "avg_exposure": float(np.mean(exposures)),
        "turnover": float(traded_arr.sum() / initial_capital),
        "total_cost": float(cost_arr.sum()),
        "trades": int(trade_flags.sum()),
        "daily_returns": daily_rets,
        "dates": idx[1:],
        "equity_curve": equity_curve,
        "exposures": exposures,
        "cost_arr": cost_arr,
        "traded_arr": traded_arr,
        "trade_flags": trade_flags,
        "full_dates": idx,
    }


def _slice_econ_period(ev: dict[str, Any], ps: str, pe: str) -> dict[str, Any]:
    """Slice continuous equity simulation into a period preserving carryover (R11)."""
    if len(ev["daily_returns"]) == 0:
        return {
            "annualized_twr": None,
            "cumulative_twr": None,
            "max_drawdown": None,
            "avg_exposure": None,
            "turnover": 0.0,
            "total_cost": 0.0,
            "trades": 0,
            "daily_returns": np.empty(0, dtype=np.float64),
            "dates": pd.DatetimeIndex([]),
            "years": 0.0,
        }
    dt = ev["dates"]
    mask = (dt >= pd.Timestamp(ps)) & (dt <= pd.Timestamp(pe))
    if not mask.any():
        return {
            "annualized_twr": None,
            "cumulative_twr": None,
            "max_drawdown": None,
            "avg_exposure": None,
            "turnover": 0.0,
            "total_cost": 0.0,
            "trades": 0,
            "daily_returns": np.empty(0, dtype=np.float64),
            "dates": pd.DatetimeIndex([]),
            "years": 0.0,
        }
    sub_rets = ev["daily_returns"][mask]
    sub_dates = dt[mask]
    first_pos = int(np.flatnonzero(mask)[0])
    anchor_date = ev["full_dates"][first_pos]
    anchor_eq = ev["equity_curve"][first_pos]
    sub_eq = np.concatenate([[anchor_eq], ev["equity_curve"][1:][mask]])
    years = max((sub_dates[-1] - anchor_date).days / 365.25, 1e-6)
    cum_twr = float(sub_eq[-1] / sub_eq[0] - 1.0)
    ann_twr = _compounded_ann_twr(sub_rets, years)
    peaks = np.maximum.accumulate(sub_eq)
    mdd = float(np.min(sub_eq / peaks - 1.0))
    return {
        "annualized_twr": ann_twr,
        "cumulative_twr": cum_twr,
        "max_drawdown": mdd,
        "avg_exposure": float(ev["exposures"][1:][mask].mean()),
        "turnover": float(ev["traded_arr"][1:][mask].sum() / anchor_eq)
        if anchor_eq > 0
        else 0.0,
        "total_cost": float(ev["cost_arr"][1:][mask].sum()),
        "trades": int(ev["trade_flags"][1:][mask].sum()),
        "daily_returns": sub_rets,
        "dates": sub_dates,
        "years": years,
    }


class ChronosMCPrimary:
    """Pinned Chronos pipeline returning raw 30 MC endpoint forecasts."""

    def __init__(self, source: dict[str, Any], device: str = "cpu"):
        import torch
        from chronos import ChronosPipeline

        self.device = device
        self.samples = int(source["samples"])
        self.source = source
        self.pipeline = ChronosPipeline.from_pretrained(
            source.get("load_target", source["model_id"]),
            revision=source["revision"],
            device_map=device,
            dtype=torch.float32,
        )

    def forecast_mc_paths(
        self,
        windows: np.ndarray,
        start_prices: np.ndarray,
        horizon: int,
        *,
        num_samples: int = 30,
        seed: int = 17,
        batch_size: int = DEFAULT_INFERENCE_BATCH_SIZE,
    ) -> np.ndarray:
        import torch

        outputs: list[np.ndarray] = []
        for batch_idx, offset in enumerate(range(0, len(windows), batch_size)):
            torch.manual_seed(seed + batch_idx)
            batch_win = windows[offset : offset + batch_size]
            context = torch.as_tensor(batch_win, dtype=torch.float32)
            forecast = self.pipeline.predict(
                context,
                prediction_length=horizon,
                num_samples=num_samples,
            )
            endpoints = forecast[:, :, -1].detach().float().cpu().numpy()
            outputs.append(endpoints.astype(np.float32))
        return (
            np.concatenate(outputs, axis=0)
            if outputs
            else np.empty((0, num_samples), dtype=np.float32)
        )


def _fit_m2_with_wd(
    x_train: np.ndarray,
    y_train: np.ndarray,
    x_val: np.ndarray,
    y_val: np.ndarray,
    *,
    variant: str,
    lookback: int,
    model_config: dict[str, Any],
    seed: int,
    device: str,
):
    import torch
    from torch import nn
    from torch.utils.data import DataLoader, TensorDataset

    from .two_stage_models import make_reliability_model

    torch.manual_seed(seed)
    model = make_reliability_model(
        variant,
        lookback=lookback,
        conv_channels=int(model_config["conv_channels"]),
        conv_kernel_size=int(model_config["conv_kernel_size"]),
        transformer_layers=int(model_config["transformer_layers"]),
        attention_heads=int(model_config["attention_heads"]),
        dropout=float(model_config["dropout"]),
        hidden_dim=int(model_config["hidden_dim"]),
    ).to(device)
    gen = torch.Generator().manual_seed(seed)
    loader = DataLoader(
        TensorDataset(
            torch.from_numpy(x_train).float(), torch.from_numpy(y_train).float()
        ),
        batch_size=int(model_config["batch_size"]),
        shuffle=True,
        generator=gen,
    )
    xv = torch.from_numpy(x_val).float().to(device)
    yv = torch.from_numpy(y_val).float().to(device)
    criterion = nn.BCEWithLogitsLoss()
    opt = torch.optim.AdamW(
        model.parameters(),
        lr=float(model_config["learning_rate"]),
        weight_decay=float(model_config.get("weight_decay", 0.01)),
    )
    best_loss = float("inf")
    best_epoch = 0
    best_state = None
    bad = 0
    for epoch in range(1, int(model_config["epochs"]) + 1):
        model.train()
        for bx, by in loader:
            opt.zero_grad(set_to_none=True)
            loss = criterion(model(bx.to(device)), by.to(device))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
        model.eval()
        with torch.no_grad():
            vl = float(criterion(model(xv), yv).item())
        if vl < best_loss:
            best_loss = vl
            best_epoch = epoch
            best_state = copy.deepcopy(model.state_dict())
            bad = 0
        else:
            bad += 1
            if bad >= int(model_config["patience"]):
                break
    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    return model, best_epoch


def _score_m2(model: Any, x: np.ndarray, device: str) -> np.ndarray:
    import torch

    if len(x) == 0:
        return np.empty(0, dtype=np.float64)
    model.eval()
    with torch.no_grad():
        logits = model(torch.from_numpy(x).float().to(device))
        return torch.sigmoid(logits).cpu().numpy().astype(np.float64)


def run_two_stage_study(
    ohlc: pd.DataFrame,
    provenance: dict[str, Any],
    instrument: str,
    *,
    protocol: str = "E3",
    output_dir: str | Path,
    execution_id: str,
    voo_ohlc: pd.DataFrame | None = None,
    primary_model: Any | None = None,
    model_id: str = DEFAULT_MODEL_ID,
    model_revision: str = DEFAULT_MODEL_REVISION,
    lookback: int = 90,
    horizon: int = 7,
    movement_threshold: float = 0.002,
    num_samples: int = 30,
    risk_cap: float = 0.20,
    minimum_coverage: float = 0.05,
    seeds: tuple[int, ...] = (17,),
    m2_learning_rate: float = 0.0003,
    m2_weight_decay: float = 0.01,
    m2_epochs: int = 60,
    m2_patience: int = 8,
    inference_batch_size: int = DEFAULT_INFERENCE_BATCH_SIZE,
    bootstrap_resamples: int = 5000,
    bootstrap_seed: int = 20261221,
    random_control_draws: int = 1000,
    random_control_seed: int = 20261219,
    device: str = "cpu",
    m1_cache_path: Path | None = None,
) -> dict[str, Any]:
    """Execute one reproducible B4 Two-Stage study protocol (E1/E2/E3)."""
    if inference_batch_size < 1:
        raise ValueError("inference_batch_size must be positive")
    out = Path(output_dir)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"Output directory must be empty: {out}")
    out.mkdir(parents=True, exist_ok=True)

    df = ohlc.copy()
    if not isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index)
    df = df.sort_index()
    if protocol == "E1":
        df = df.loc[(df.index >= "2000-01-03") & (df.index <= "2025-11-11")]
    elif protocol not in {"E2", "E3"}:
        raise ValueError(f"Unsupported protocol: {protocol}")

    close = pd.to_numeric(df["Close"], errors="raise")
    windows = build_windows(
        close, lookback=lookback, horizon=horizon, movement_threshold=movement_threshold
    )
    vol20 = negative_trailing_volatility(close, window=20)
    vol20_by_win = vol20.iloc[windows.decision_indices].to_numpy(dtype=np.float64)

    if protocol == "E3":
        folds = build_e3_annual_folds(
            df.index, lookback=lookback, horizon=horizon, years=tuple(range(2015, 2027))
        )
    else:
        split = build_split_plan(
            len(df),
            windows.decision_indices,
            windows.target_indices,
            {
                "primary_train": 0.50,
                "primary_validation": 0.10,
                "meta_train": 0.70,
                "meta_validation": 0.15,
            },
        )
        folds = [
            {
                "fold_id": protocol,
                "year": None,
                "boundaries": split["boundaries"],
                "indices": split["indices"],
                "decision_indices": windows.decision_indices,
                "target_indices": windows.target_indices,
            }
        ]

    needed_positions = np.unique(
        np.concatenate(
            [
                np.concatenate(
                    [
                        f["indices"]["m1_validation"],
                        f["indices"]["m2_training"],
                        f["indices"]["m2_model_validation"],
                        f["indices"]["m2_threshold_validation"],
                        f["indices"]["final_test"],
                    ]
                )
                for f in folds
            ]
        )
    )
    win_sha = windows_content_sha256(windows.windows[needed_positions])
    source = resolve_primary_source(
        {"model_id": model_id, "revision": model_revision, "samples": num_samples}
    )
    m2_cfg = {
        **DEFAULT_M2_CONFIG,
        "learning_rate": float(m2_learning_rate),
        "weight_decay": float(m2_weight_decay),
        "epochs": int(m2_epochs),
        "patience": int(m2_patience),
    }

    pred_rows: list[dict[str, Any]] = []
    outcome_rows: list[dict[str, Any]] = []
    fold_rows: list[dict[str, Any]] = []
    causal_rows: list[dict[str, Any]] = []
    rc_rows: list[dict[str, Any]] = []
    econ_rows: list[dict[str, Any]] = []
    h_results: dict[str, Any] = {}
    n_rf_fits = 0
    n_m2_fits = 0
    cache_hits = 0

    for seed in seeds:
        # R14: Explicit per-seed M1 stream (never silently reuse seeds[0] across sensitivity seeds).
        expected_cache_meta = {
            "execution_id": execution_id,
            "input_digest": str(provenance.get("input_digest", "")),
            "date_start": str(df.index[0].date()),
            "date_end": str(df.index[-1].date()),
            "model_id": model_id,
            "model_revision": model_revision,
            "m1_seed": int(seed),
            "inference_batch_size": int(inference_batch_size),
            "lookback": int(lookback),
            "horizon": int(horizon),
            "movement_threshold": float(movement_threshold),
            "num_samples": int(num_samples),
            "windows_sha256": win_sha,
        }
        seed_cache_file = (
            m1_cache_path.with_name(
                f"{m1_cache_path.stem}_s{seed}{m1_cache_path.suffix}"
            )
            if m1_cache_path is not None
            else None
        )
        if seed_cache_file is not None and seed_cache_file.exists():
            data = np.load(seed_cache_file, allow_pickle=False)
            validate_m1_cache_metadata(data, expected_cache_meta)
            cached_pos = data["positions"]
            cached_paths = data["mc_paths"]
            pos_map = {int(p): i for i, p in enumerate(cached_pos.tolist())}
            if not all(int(p) in pos_map for p in needed_positions.tolist()):
                raise ValueError(
                    "M1 cache does not cover all required forecast positions"
                )
            mc_paths = np.stack(
                [cached_paths[pos_map[int(p)]] for p in needed_positions]
            )
            cache_hits += 1
        else:
            if primary_model is None:
                primary_model = ChronosMCPrimary(source, device=device)
            mc_paths = primary_model.forecast_mc_paths(
                windows.windows[needed_positions],
                windows.start_prices[needed_positions],
                horizon=horizon,
                num_samples=num_samples,
                seed=int(seed),
                batch_size=int(inference_batch_size),
            )
            if seed_cache_file is not None:
                seed_cache_file.parent.mkdir(parents=True, exist_ok=True)
                np.savez_compressed(
                    seed_cache_file,
                    positions=needed_positions,
                    mc_paths=mc_paths,
                    **{
                        f"meta_{k}": np.array(v) for k, v in expected_cache_meta.items()
                    },
                )

        all_p_up = np.full(len(windows.labels), np.nan, dtype=np.float64)
        all_p_dn = np.full(len(windows.labels), np.nan, dtype=np.float64)
        all_pi = np.full(len(windows.labels), np.nan, dtype=np.float64)
        for local_i, win_pos in enumerate(needed_positions.tolist()):
            pts = mc_paths[local_i]
            sp = float(windows.start_prices[win_pos])
            rets = pts / sp - 1.0
            all_p_up[win_pos] = float((rets > movement_threshold).mean())
            all_p_dn[win_pos] = float((rets < -movement_threshold).mean())
            all_pi[win_pos] = predictive_interval_score(pts, sp)

        rng_rand = np.random.default_rng(random_control_seed + int(seed))
        seed_test_records: list[dict[str, Any]] = []
        fold_majority_map: dict[str, int] = {}

        for fold in folds:
            fid = fold["fold_id"]
            f_idx = fold["indices"]
            m1_val_idx = f_idx["m1_validation"]
            m2_tr_idx = f_idx["m2_training"]
            m2_mv_idx = f_idx["m2_model_validation"]
            m2_th_idx = f_idx["m2_threshold_validation"]
            test_idx = f_idx["final_test"]
            if len(m1_val_idx) < 2 or len(test_idx) == 0:
                fold_rows.append(
                    {
                        "seed": seed,
                        "fold_id": fid,
                        "status": "insufficient_m1_val_or_test",
                        "n_test": len(test_idx),
                    }
                )
                continue

            # Historical majority class strictly from pre-test labels (R10).
            pre_labels = windows.labels[
                np.unique(np.concatenate([m1_val_idx, m2_tr_idx, m2_mv_idx, m2_th_idx]))
            ]
            vals, cnts = np.unique(pre_labels, return_counts=True)
            fold_majority_map[fid] = int(vals[int(np.argmax(cnts))]) if len(vals) else 1

            dir_thr = calibrate_direction_thresholds(
                all_p_up[m1_val_idx], all_p_dn[m1_val_idx], windows.labels[m1_val_idx]
            )
            preds = np.zeros(len(windows.labels), dtype=np.int8)
            eval_pool = np.unique(
                np.concatenate([m2_tr_idx, m2_mv_idx, m2_th_idx, test_idx])
            )
            preds[eval_pool] = classify_directions(
                all_p_up[eval_pool], all_p_dn[eval_pool], **dir_thr
            )

            method_scores: dict[str, np.ndarray] = {
                m: np.full(len(test_idx), np.nan, dtype=np.float64)
                for m in COMPARISON_METHODS
            }
            method_acc: dict[str, np.ndarray] = {
                m: np.zeros(len(test_idx), dtype=bool) for m in COMPARISON_METHODS
            }
            method_status: dict[str, dict[str, str]] = {
                m: {"up": "not_applicable", "down": "not_applicable"}
                for m in COMPARISON_METHODS
            }

            method_acc["A"] = preds[test_idx] != 0
            method_scores["A"] = np.where(preds[test_idx] != 0, 1.0, np.nan)

            def _side_scores(arr_up, arr_dn, idxs, _preds=preds):
                d = _preds[idxs]
                return np.where(
                    d == 1, arr_up[idxs], np.where(d == -1, arr_dn[idxs], np.nan)
                )

            for method_key, full_up, full_dn in (
                ("B", all_p_up, all_p_dn),
                ("C", all_pi, all_pi),
                ("F", vol20_by_win, vol20_by_win),
            ):
                th_sc = _side_scores(full_up, full_dn, m2_th_idx)
                te_sc = _side_scores(full_up, full_dn, test_idx)
                method_scores[method_key] = te_sc
                for side, sname in ((1, "up"), (-1, "down")):
                    cal_m = np.flatnonzero(
                        (preds[m2_th_idx] == side) & np.isfinite(th_sc)
                    )
                    te_m = np.flatnonzero(preds[test_idx] == side)
                    if len(cal_m) < 5:
                        method_status[method_key][sname] = (
                            "insufficient_calibration_samples"
                        )
                        continue
                    c_raw = th_sc[cal_m]
                    lo, hi = float(np.min(c_raw)), float(np.max(c_raw))
                    if hi > lo:
                        c_norm = np.clip((c_raw - lo) / (hi - lo), 0.0, 1.0)
                        t_norm = np.clip(
                            (np.nan_to_num(te_sc[te_m], nan=lo - 1.0) - lo) / (hi - lo),
                            0.0,
                            1.0,
                        )
                    else:
                        c_norm = np.full(len(c_raw), 0.5)
                        t_norm = np.full(len(te_m), 0.5)
                    op = select_reliability_threshold(
                        c_norm,
                        preds[m2_th_idx[cal_m]] == windows.labels[m2_th_idx[cal_m]],
                        risk_cap=risk_cap,
                        minimum_coverage=minimum_coverage,
                    )
                    method_status[method_key][sname] = (
                        "feasible"
                        if op["feasible"]
                        else "no_feasible_validation_threshold"
                    )
                    if op["feasible"] and len(te_m):
                        valid_te = np.isfinite(te_sc[te_m])
                        method_acc[method_key][te_m] = (
                            apply_reliability_threshold(t_norm, op) & valid_te
                        )

            rand_scores = rng_rand.random(len(test_idx))
            method_scores["E"] = np.where(preds[test_idx] != 0, rand_scores, np.nan)

            for side, sname in ((1, "up"), (-1, "down")):
                s_tr = m2_tr_idx[preds[m2_tr_idx] == side]
                s_mv = m2_mv_idx[preds[m2_mv_idx] == side]
                s_th = m2_th_idx[preds[m2_th_idx] == side]
                s_te_local = np.flatnonzero(preds[test_idx] == side)
                s_te = test_idx[s_te_local]
                y_tr = (preds[s_tr] == windows.labels[s_tr]).astype(np.float32)
                y_mv = (preds[s_mv] == windows.labels[s_mv]).astype(np.float32)
                y_th = preds[s_th] == windows.labels[s_th]

                if len(s_tr) < 10 or len(s_th) < 5:
                    method_status["D"][sname] = "insufficient_samples"
                else:
                    n_rf_fits += 1
                    rf = RandomForestClassifier(
                        n_estimators=200, min_samples_leaf=10, random_state=int(seed)
                    )
                    rf.fit(windows.windows[s_tr], y_tr.astype(np.int8))
                    if len(rf.classes_) == 1:
                        const_p = float(rf.classes_[0])
                        th_p = np.full(len(s_th), const_p)
                        te_p = np.full(len(s_te), const_p)
                    else:
                        pos_col = int(np.flatnonzero(rf.classes_ == 1)[0])
                        th_p = rf.predict_proba(windows.windows[s_th])[:, pos_col]
                        te_p = (
                            rf.predict_proba(windows.windows[s_te])[:, pos_col]
                            if len(s_te)
                            else np.empty(0)
                        )
                    op = select_reliability_threshold(
                        th_p, y_th, risk_cap=risk_cap, minimum_coverage=minimum_coverage
                    )
                    method_status["D"][sname] = (
                        "feasible"
                        if op["feasible"]
                        else "no_feasible_validation_threshold"
                    )
                    if len(s_te):
                        method_scores["D"][s_te_local] = te_p
                        method_acc["D"][s_te_local] = apply_reliability_threshold(
                            te_p, op
                        )

                for m_key, variant in M2_VARIANT_MAP.items():
                    if len(s_tr) < 20 or len(s_mv) < 5 or len(s_th) < 5:
                        method_status[m_key][sname] = "insufficient_samples"
                        continue
                    n_m2_fits += 1
                    model, _best_ep = _fit_m2_with_wd(
                        windows.windows[s_tr],
                        y_tr,
                        windows.windows[s_mv],
                        y_mv,
                        variant=variant,
                        lookback=lookback,
                        model_config=m2_cfg,
                        seed=int(seed),
                        device=device,
                    )
                    th_p = _score_m2(model, windows.windows[s_th], device)
                    op = select_reliability_threshold(
                        th_p, y_th, risk_cap=risk_cap, minimum_coverage=minimum_coverage
                    )
                    method_status[m_key][sname] = (
                        "feasible"
                        if op["feasible"]
                        else "no_feasible_validation_threshold"
                    )
                    if len(s_te):
                        te_p = _score_m2(model, windows.windows[s_te], device)
                        method_scores[m_key][s_te_local] = te_p
                        method_acc[m_key][s_te_local] = apply_reliability_threshold(
                            te_p, op
                        )

            fold_rows.append(
                {
                    "seed": seed,
                    "fold_id": fid,
                    "status": "ok",
                    "n_m1_val": len(m1_val_idx),
                    "n_m2_train": len(m2_tr_idx),
                    "n_m2_model_val": len(m2_mv_idx),
                    "n_m2_threshold_val": len(m2_th_idx),
                    "n_test": len(test_idx),
                    "n_m1_directional_test": int((preds[test_idx] != 0).sum()),
                    "historical_majority_class": fold_majority_map[fid],
                    "tau_up": dir_thr["tau_up"],
                    "tau_down": dir_thr["tau_down"],
                }
            )

            te_dates = windows.decision_dates[test_idx]
            te_tgt_dates = windows.target_end_dates[test_idx]
            te_dirs = preds[test_idx]
            te_truth = windows.labels[test_idx]
            te_correct = te_dirs == te_truth

            for i in range(len(test_idx)):
                d_str = str(te_dates[i].date())
                rec: dict[str, Any] = {
                    "seed": seed,
                    "protocol": protocol,
                    "fold_id": fid,
                    "instrument": instrument,
                    "decision_date": d_str,
                    "target_end_date": str(te_tgt_dates[i].date()),
                    "primary_direction": int(te_dirs[i]),
                    "truth": int(te_truth[i]),
                    "historical_majority_class": fold_majority_map[fid],
                    "p_up": float(all_p_up[test_idx[i]]),
                    "p_down": float(all_p_dn[test_idx[i]]),
                }
                for m_key in COMPARISON_METHODS:
                    rec[f"score_{m_key}"] = _finite_or_none(method_scores[m_key][i])
                    rec[f"acc_{m_key}"] = bool(method_acc[m_key][i])
                seed_test_records.append(rec)
                outcome_rows.append(
                    {
                        "seed": seed,
                        "fold_id": fid,
                        "instrument": instrument,
                        "decision_date": d_str,
                        "target_end_date": str(te_tgt_dates[i].date()),
                        "realized_return": float(windows.returns[test_idx[i]]),
                        "truth": int(te_truth[i]),
                    }
                )
                for m_key in COMPARISON_METHODS:
                    pred_rows.append(
                        {
                            "seed": seed,
                            "fold_id": fid,
                            "instrument": instrument,
                            "method": m_key,
                            "decision_date": d_str,
                            "target_end_date": str(te_tgt_dates[i].date()),
                            "primary_direction": int(te_dirs[i]),
                            "reliability_score": _finite_or_none(
                                method_scores[m_key][i]
                            ),
                            "accepted": bool(method_acc[m_key][i]),
                        }
                    )

            for m_key in COMPARISON_METHODS:
                eligible = te_dirs != 0
                sel = eligible & method_acc[m_key]
                n_el = int(eligible.sum())
                n_ac = int(sel.sum())
                causal_rows.append(
                    {
                        "seed": seed,
                        "fold_id": fid,
                        "method": m_key,
                        "m1_directional_denominator": n_el,
                        "accepted": n_ac,
                        "realized_coverage": (n_ac / n_el) if n_el else None,
                        "selective_risk": float(1.0 - te_correct[sel].mean())
                        if n_ac
                        else None,
                        "status_up": method_status[m_key]["up"],
                        "status_down": method_status[m_key]["down"],
                    }
                )
                date_ord = np.arange(len(test_idx))
                side_curves = {}
                for side, sname in ((1, "up"), (-1, "down")):
                    smask = np.flatnonzero(te_dirs == side)
                    scurve = expost_coverage_curve(
                        method_scores[m_key][smask],
                        te_correct[smask],
                        date_ord[smask],
                        EXPOST_COVERAGES,
                    )
                    side_curves[sname] = scurve
                    for r in scurve:
                        rc_rows.append(
                            {
                                "seed": seed,
                                "fold_id": fid,
                                "method": m_key,
                                "side": sname,
                                **r,
                            }
                        )
                for ci, c_target in enumerate(EXPOST_COVERAGES):
                    up_r = side_curves["up"][ci]
                    dn_r = side_curves["down"][ci]
                    acc_tot = up_r["accepted"] + dn_r["accepted"]
                    den_tot = up_r["denominator"] + dn_r["denominator"]
                    corr_tot = up_r["correct_count"] + dn_r["correct_count"]
                    rc_rows.append(
                        {
                            "seed": seed,
                            "fold_id": fid,
                            "method": m_key,
                            "side": "merged",
                            "coverage_target": float(c_target),
                            "denominator": den_tot,
                            "accepted": acc_tot,
                            "realized_coverage": (acc_tot / den_tot)
                            if den_tot
                            else None,
                            "correct_count": corr_tot,
                            "selective_risk": (1.0 - corr_tot / acc_tot)
                            if acc_tot
                            else None,
                        }
                    )

        periods = (
            {
                "research": ("2015-01-01", "2019-12-31"),
                "historical_oos": ("2020-01-01", "2026-12-31"),
                "full": ("2015-01-01", "2026-12-31"),
            }
            if protocol == "E3"
            else {protocol.lower(): ("1900-01-01", "2100-01-01")}
        )

        # R11: Continuous economic simulation sliced by period with carryover.
        seed_econ_full: dict[str, dict[str, Any]] = {}
        rec_df = pd.DataFrame(seed_test_records)
        if instrument in {"SPY", "QQQ"} and not rec_df.empty:
            rec_df["decision_ts"] = pd.to_datetime(rec_df["decision_date"])
            start_dt, end_dt = rec_df["decision_ts"].min(), rec_df["decision_ts"].max()
            sub_ohlc = df.loc[(df.index >= start_dt) & (df.index <= end_dt)]
            for m_key, bps in (("A", 0.0), ("A", 10.0), ("G3", 0.0), ("G3", 10.0)):
                sig = pd.Series(0, index=sub_ohlc.index, dtype=np.int8)
                for _, r in rec_df.iterrows():
                    if bool(r[f"acc_{m_key}"]):
                        sig.loc[r["decision_ts"]] = int(r["primary_direction"])
                ev = simulate_fixed_exposure_1x_0x(sub_ohlc, sig, cost_bps=bps)
                seed_econ_full[f"{m_key}_{int(bps)}bps"] = ev
            seed_econ_full[f"{instrument}_BH"] = simulate_fixed_exposure_1x_0x(
                sub_ohlc,
                pd.Series(0, index=sub_ohlc.index, dtype=np.int8),
                cost_bps=0.0,
            )
            if voo_ohlc is not None:
                vdf = voo_ohlc.sort_index()
                vsub = vdf.loc[(vdf.index >= start_dt) & (vdf.index <= end_dt)]
                if len(vsub) >= 2:
                    seed_econ_full["VOO_BH"] = simulate_fixed_exposure_1x_0x(
                        vsub,
                        pd.Series(0, index=vsub.index, dtype=np.int8),
                        cost_bps=0.0,
                    )
            for pname, (ps, pe) in periods.items():
                for strat_name, full_ev in seed_econ_full.items():
                    sl = _slice_econ_period(full_ev, ps, pe)
                    econ_rows.append(
                        {
                            "seed": seed,
                            "period": pname,
                            "instrument": "VOO"
                            if strat_name == "VOO_BH"
                            else instrument,
                            "strategy": strat_name,
                            "annualized_twr": sl["annualized_twr"],
                            "cumulative_twr": sl["cumulative_twr"],
                            "max_drawdown": sl["max_drawdown"],
                            "avg_exposure": sl["avg_exposure"],
                            "turnover": sl["turnover"],
                            "total_cost": sl["total_cost"],
                            "trades": sl["trades"],
                        }
                    )

        # R05–R10: Statistical tests over FULL common chronological trading-day index.
        alpha_bonf = 0.05 / 7.0
        if not rec_df.empty:
            seed_h: dict[str, Any] = {}
            for pname, (ps, pe) in periods.items():
                pdf = (
                    rec_df[
                        (rec_df["decision_date"] >= ps)
                        & (rec_df["decision_date"] <= pe)
                    ]
                    .sort_values("decision_date")
                    .reset_index(drop=True)
                )
                if pdf.empty:
                    continue
                common_fids = pdf["fold_id"].to_numpy()
                is_dir = (pdf["primary_direction"] != 0).to_numpy(dtype=bool)
                is_corr = (pdf["primary_direction"] == pdf["truth"]).to_numpy(
                    dtype=bool
                )
                always_up = (pdf["truth"] == 1).to_numpy(dtype=bool)
                maj_ok = (pdf["historical_majority_class"] == pdf["truth"]).to_numpy(
                    dtype=bool
                )

                # Build ex-post Risk@20% masks aligned to FULL common trading-day index.
                def _expost20_full_mask(method_key: str, _pdf=pdf) -> np.ndarray:
                    mask = np.zeros(len(_pdf), dtype=bool)
                    dir_sub = _pdf[_pdf["primary_direction"] != 0]
                    for (_fid, _side), grp in dir_sub.groupby(
                        ["fold_id", "primary_direction"]
                    ):
                        sc = grp[f"score_{method_key}"].to_numpy(dtype=np.float64)
                        valid = np.flatnonzero(np.isfinite(sc))
                        k = min(math.floor(0.20 * len(grp)), len(valid))
                        if k > 0:
                            ord_idx = valid[
                                np.lexsort((np.arange(len(valid)), -sc[valid]))
                            ][:k]
                            mask[grp.index[ord_idx].to_numpy()] = True
                    return mask

                g3_mask = _expost20_full_mask("G3")
                b_mask = _expost20_full_mask("B")
                c_mask = _expost20_full_mask("C")
                d_mask = _expost20_full_mask("D")
                f_mask = _expost20_full_mask("F")

                # R08: Per-fold, per-direction 1,000-draw matched random baseline E.
                expected_e = np.full(len(pdf), np.nan, dtype=np.float64)
                e_diag: dict[str, Any] = {}
                dir_sub = pdf[pdf["primary_direction"] != 0]
                for (fid_v, side_v), grp in dir_sub.groupby(
                    ["fold_id", "primary_direction"]
                ):
                    g_idx = grp.index.to_numpy()
                    k_g3 = int(g3_mask[g_idx].sum())
                    rb = matched_random_baseline_expected(
                        is_corr[g_idx],
                        k_g3,
                        n_draws=random_control_draws,
                        seed=random_control_seed + int(seed) + int(side_v == 1),
                    )
                    e_diag[f"{fid_v}:{side_v}"] = rb
                    if rb["analytical_expected_rate"] is not None:
                        expected_e[g_idx] = rb["analytical_expected_rate"]

                # R10: Actually execute L=7 (primary) AND L=14/21/30 sensitivities!
                suites: dict[int, dict[str, Any]] = {}
                for block_len in BLOCK_LENGTHS:
                    out_b: dict[str, Any] = {
                        "H01": paired_selective_risk_improvement_bootstrap(
                            is_corr,
                            is_dir,
                            np.ones(len(pdf), dtype=bool) & is_dir,
                            common_fids,
                            block_length=block_len,
                            n_resamples=bootstrap_resamples,
                            seed=bootstrap_seed + HYPOTHESIS_SEED_OFFSETS["H01"],
                            alpha=alpha_bonf,
                            expected_rate_b=always_up.astype(np.float64),
                        ),
                        "H02": paired_selective_risk_improvement_bootstrap(
                            is_corr,
                            g3_mask,
                            g3_mask,
                            common_fids,
                            block_length=block_len,
                            n_resamples=bootstrap_resamples,
                            seed=bootstrap_seed + HYPOTHESIS_SEED_OFFSETS["H02"],
                            alpha=alpha_bonf,
                            expected_rate_b=expected_e,
                        ),
                    }
                    out_b["H01"]["historical_majority_class_accuracy"] = (
                        float(maj_ok[is_dir].mean()) if is_dir.any() else None
                    )
                    out_b["H02"]["random_baseline_by_fold_side"] = e_diag
                    for h_name, ctrl_mask in (
                        ("H03", b_mask),
                        ("H04_vs_C", c_mask),
                        ("H04_vs_D", d_mask),
                        ("H04_vs_F", f_mask),
                    ):
                        out_b[h_name] = paired_selective_risk_improvement_bootstrap(
                            is_corr,
                            g3_mask,
                            ctrl_mask,
                            common_fids,
                            block_length=block_len,
                            n_resamples=bootstrap_resamples,
                            seed=bootstrap_seed + HYPOTHESIS_SEED_OFFSETS[h_name],
                            alpha=alpha_bonf,
                        )
                    if "G3_10bps" in seed_econ_full and "A_10bps" in seed_econ_full:
                        sl_g = _slice_econ_period(seed_econ_full["G3_10bps"], ps, pe)
                        sl_a = _slice_econ_period(seed_econ_full["A_10bps"], ps, pe)
                        if len(sl_g["daily_returns"]) > 0 and len(
                            sl_g["daily_returns"]
                        ) == len(sl_a["daily_returns"]):
                            out_b["H05"] = paired_annualized_twr_diff_bootstrap(
                                sl_g["daily_returns"],
                                sl_a["daily_returns"],
                                sl_g["dates"].year.astype(str).to_numpy(),
                                years=sl_g["years"],
                                block_length=block_len,
                                n_resamples=bootstrap_resamples,
                                seed=bootstrap_seed + HYPOTHESIS_SEED_OFFSETS["H05"],
                                alpha=alpha_bonf,
                            )
                        else:
                            out_b["H05"] = {
                                "status": "inconclusive",
                                "reason": "empty_period",
                            }
                    else:
                        out_b["H05"] = {
                            "status": "not_applicable",
                            "reason": "prediction_only_instrument",
                        }
                    suites[block_len] = out_b
                p_out = suites[7]
                p_out["block_length_sensitivity"] = {
                    f"L_{bl}": suites[bl] for bl in BLOCK_LENGTHS if bl != 7
                }
                seed_h[pname] = p_out
            h_results[f"seed_{seed}"] = seed_h

    pd.DataFrame(pred_rows).to_csv(out / "predictions.csv", index=False)
    pd.DataFrame(outcome_rows).to_csv(out / "outcomes.csv", index=False)
    pd.DataFrame(rc_rows).to_csv(out / "risk_coverage_metrics.csv", index=False)
    pd.DataFrame(causal_rows).to_csv(out / "causal_selection_metrics.csv", index=False)
    pd.DataFrame(econ_rows).to_csv(out / "economic_diagnostics.csv", index=False)
    pd.DataFrame(fold_rows).to_csv(out / "fold_diagnostics.csv", index=False)
    (out / "hypotheses.json").write_text(_canonical_json(h_results), encoding="utf-8")

    canonical_hashes = {name: _sha256_file(out / name) for name in CANONICAL_FILES}
    (out / "canonical_hashes.json").write_text(
        _canonical_json(canonical_hashes), encoding="utf-8"
    )

    run_record = {
        "execution_id": execution_id,
        "status": "engineering_exploration",
        "created_at": datetime.now(UTC).isoformat(),
        "instrument": instrument,
        "protocol": protocol,
        "snapshot": provenance,
        "point_in_time": provenance.get("point_in_time", "unverified"),
        "pretraining_contamination": "unverified",
        "model": {key: val for key, val in source.items() if key != "load_target"},
        "parameters": {
            "lookback": lookback,
            "horizon": horizon,
            "movement_threshold": movement_threshold,
            "num_samples": num_samples,
            "inference_batch_size": int(inference_batch_size),
            "predictive_interval_formula": "-(q0.9 - q0.1) / decision_close (R01 approved 80% interval)",
            "risk_cap": risk_cap,
            "minimum_coverage": minimum_coverage,
            "seeds": list(seeds),
            "m2_config": m2_cfg,
            "bootstrap_resamples": bootstrap_resamples,
            "bootstrap_seed": bootstrap_seed,
            "hypothesis_seed_offsets": HYPOTHESIS_SEED_OFFSETS,
            "block_lengths": list(BLOCK_LENGTHS),
            "bonferroni_tests": 7,
        },
        "execution_metadata": {
            "python": platform.python_version(),
            "torch": _dist_version("torch"),
            "chronos_forecasting": _dist_version("chronos-forecasting"),
            "scikit_learn": _dist_version("scikit-learn"),
            "device": device,
            "inference_batch_size": int(inference_batch_size),
            "m1_cache_hits": cache_hits,
            "m1_unique_windows": len(needed_positions),
            "windows_sha256": win_sha,
            "n_rf_fits": n_rf_fits,
            "n_m2_fits": n_m2_fits,
        },
        "limitations": [
            "Uses public pretrained amazon/chronos-t5-tiny, NOT the paper's fine-tuned T5-Large checkpoint.",
            "Snapshot point-in-time availability and model pretraining contamination are unverified.",
            "Historical OOS is not prospective out-of-sample validation.",
            "Yahoo Close/Open are split-adjusted; Cash dividends are credited on ex-date without double-counting splits.",
        ],
    }
    (out / "run.json").write_text(_canonical_json(run_record), encoding="utf-8")

    checksums = {
        name: _sha256_file(out / name)
        for name in (*CANONICAL_FILES, "canonical_hashes.json", "run.json")
    }
    (out / "checksums.json").write_text(_canonical_json(checksums), encoding="utf-8")
    return run_record
