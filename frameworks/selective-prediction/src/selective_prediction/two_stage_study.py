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
DEFAULT_MODEL_ID = "amazon/chronos-t5-tiny"
DEFAULT_MODEL_REVISION = "29d808298f1a62493e7b9a5e08529d0d930fa189"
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
        # Stable sort: higher score first, earlier date first on tie.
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
                # Cross-year matured targets remain in decision year, bounded by series end.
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
    """Circular moving-block bootstrap resampling strictly inside each fold."""
    x = np.asarray(diffs, dtype=np.float64)
    f = np.asarray(fold_ids)
    n_total = len(x)
    ci_level = 1.0 - alpha
    if n_total == 0:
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
            "reason": "empty_sample",
        }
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
            "reason": "no_finite_values",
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
    fold_arrays = [x[(f == fid) & finite_mask] for fid in unique_folds]
    fold_arrays = [arr for arr in fold_arrays if len(arr) > 0]
    boot_means = np.empty(n_resamples, dtype=np.float64)
    valid_reps = 0
    for b in range(n_resamples):
        total_sum = 0.0
        total_len = 0
        for arr in fold_arrays:
            m = len(arr)
            if m == 0:
                continue
            L = min(block_length, m)
            n_blocks = math.ceil(m / L)
            starts = rng.integers(0, m, size=n_blocks)
            idx = np.concatenate([(s + np.arange(L)) % m for s in starts])[:m]
            total_sum += float(arr[idx].sum())
            total_len += m
        if total_len > 0:
            boot_means[b] = total_sum / total_len
            valid_reps += 1
        else:
            boot_means[b] = np.nan
    invalid_prop = 1.0 - (valid_reps / n_resamples)
    valid_vals = boot_means[np.isfinite(boot_means)]
    if invalid_prop > 0.05 or len(valid_vals) == 0:
        return {
            "point_estimate": point,
            "ci_low": None,
            "ci_high": None,
            "ci_level": ci_level,
            "n_obs": valid_n,
            "block_length": block_length,
            "n_resamples": n_resamples,
            "valid_replicates": len(valid_vals),
            "invalid_proportion": float(invalid_prop),
            "status": "inconclusive",
            "reason": "insufficient_valid_replicates",
        }
    lo = float(np.quantile(valid_vals, alpha / 2.0))
    hi = float(np.quantile(valid_vals, 1.0 - alpha / 2.0))
    if lo > 0.0:
        status = "positive_evidence"
    elif hi <= 0.0:
        status = "no_positive_evidence"
    else:
        status = "inconclusive"
    return {
        "point_estimate": point,
        "ci_low": lo,
        "ci_high": hi,
        "ci_level": ci_level,
        "n_obs": valid_n,
        "block_length": block_length,
        "n_resamples": n_resamples,
        "valid_replicates": len(valid_vals),
        "invalid_proportion": float(invalid_prop),
        "status": status,
        "reason": None,
    }


def simulate_fixed_exposure_1x_0x(
    ohlc: pd.DataFrame,
    signals: pd.Series,
    *,
    cost_bps: float = 10.0,
    initial_capital: float = 100_000.0,
) -> dict[str, Any]:
    """Causal 1x/0x next-open economic diagnostic with cash dividends and costs.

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
        }
    # Start 100% invested at session 0 close without initial entry cost (consistent with B3).
    shares = initial_capital / closes[0]
    cash = 0.0
    equity_curve = np.empty(n, dtype=np.float64)
    exposures = np.empty(n, dtype=np.float64)
    equity_curve[0] = initial_capital
    exposures[0] = 1.0
    total_cost = 0.0
    total_traded = 0.0
    trades = 0
    for t in range(1, n):
        # Credit cash dividend on ex-date.
        if divs[t] > 0.0 and shares > 0.0:
            cash += shares * divs[t]
        target_exp = 0.0 if sig[t - 1] == -1 else 1.0
        # Rebalance at open[t].
        eq_open = shares * opens[t] + cash
        target_val = eq_open * target_exp
        cur_val = shares * opens[t]
        delta_val = target_val - cur_val
        if abs(delta_val) > 1e-8 * eq_open:
            traded = abs(delta_val)
            cost = traded * fee_rate
            if delta_val > 0:
                buy_val = max(0.0, cash - cost)
                cost = buy_val * fee_rate
                shares += buy_val / opens[t]
                cash -= buy_val + cost
                total_traded += buy_val
            else:
                sell_val = cur_val - target_val
                shares -= sell_val / opens[t]
                cash += sell_val - cost
                total_traded += sell_val
            total_cost += cost
            trades += 1
        eq_close = shares * closes[t] + cash
        equity_curve[t] = eq_close
        exposures[t] = (shares * closes[t] / eq_close) if eq_close > 0 else 0.0
    daily_rets = np.diff(equity_curve) / equity_curve[:-1]
    cum_twr = float(equity_curve[-1] / equity_curve[0] - 1.0)
    years = max((idx[-1] - idx[0]).days / 365.25, 1e-6)
    ann_twr = float((equity_curve[-1] / equity_curve[0]) ** (1.0 / years) - 1.0)
    peaks = np.maximum.accumulate(equity_curve)
    mdd = float(np.min(equity_curve / peaks - 1.0))
    return {
        "annualized_twr": ann_twr,
        "cumulative_twr": cum_twr,
        "max_drawdown": mdd,
        "avg_exposure": float(np.mean(exposures)),
        "turnover": float(total_traded / initial_capital),
        "total_cost": float(total_cost),
        "trades": trades,
        "daily_returns": daily_rets,
        "dates": idx[1:],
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
        batch_size: int = 16,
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


def _score_m2(model, x: np.ndarray, device: str) -> np.ndarray:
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
    inference_batch_size: int = 16,
    bootstrap_resamples: int = 5000,
    bootstrap_seed: int = 20261221,
    random_control_draws: int = 1000,
    random_control_seed: int = 20261219,
    device: str = "cpu",
    m1_cache_path: Path | None = None,
) -> dict[str, Any]:
    """Execute one reproducible B4 Two-Stage study protocol (E1/E2/E3)."""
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

    # Collect unique forecast window positions strictly within this execution.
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
    source = resolve_primary_source(
        {"model_id": model_id, "revision": model_revision, "samples": num_samples}
    )
    cache_hit = False
    if m1_cache_path is not None and m1_cache_path.exists():
        data = np.load(m1_cache_path, allow_pickle=False)
        if str(data["execution_id"].item()) != execution_id:
            raise ValueError("M1 cache belongs to a different execution_id")
        if str(data["model_revision"].item()) != model_revision:
            raise ValueError("M1 cache model_revision mismatch")
        if str(data["instrument"].item()) != instrument:
            raise ValueError("M1 cache instrument mismatch")
        cached_pos = data["positions"]
        cached_paths = data["mc_paths"]
        pos_map = {int(p): i for i, p in enumerate(cached_pos.tolist())}
        if all(int(p) in pos_map for p in needed_positions.tolist()):
            mc_paths = np.stack(
                [cached_paths[pos_map[int(p)]] for p in needed_positions]
            )
            cache_hit = True
        else:
            raise ValueError("M1 cache does not cover all required forecast positions")
    else:
        if primary_model is None:
            primary_model = ChronosMCPrimary(source, device=device)
        mc_paths = primary_model.forecast_mc_paths(
            windows.windows[needed_positions],
            windows.start_prices[needed_positions],
            horizon=horizon,
            num_samples=num_samples,
            seed=seeds[0],
            batch_size=inference_batch_size,
        )
        if m1_cache_path is not None:
            m1_cache_path.parent.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(
                m1_cache_path,
                execution_id=np.array(execution_id),
                model_revision=np.array(model_revision),
                instrument=np.array(instrument),
                positions=needed_positions,
                mc_paths=mc_paths,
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

    rng_rand = np.random.default_rng(random_control_seed)
    n_rf_fits = 0
    n_m2_fits = 0

    for seed in seeds:
        # Collect per-seed test records for statistical tests & economic diagnostics.
        seed_test_records: list[dict[str, Any]] = []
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

            # Build per-method scores & causal acceptance on test_idx.
            method_scores: dict[str, np.ndarray] = {
                m: np.full(len(test_idx), np.nan, dtype=np.float64)
                for m in COMPARISON_METHODS
            }
            method_acc: dict[str, np.ndarray] = {
                m: np.zeros(len(test_idx), dtype=bool) for m in COMPARISON_METHODS
            }
            method_thr: dict[str, dict[str, float | None]] = {
                m: {"up": None, "down": None} for m in COMPARISON_METHODS
            }
            method_status: dict[str, dict[str, str]] = {
                m: {"up": "not_applicable", "down": "not_applicable"}
                for m in COMPARISON_METHODS
            }

            # Method A: M1 Only (accept every directional signal)
            method_acc["A"] = preds[test_idx] != 0
            method_scores["A"] = np.where(preds[test_idx] != 0, 1.0, np.nan)

            # Static scores (B, C, F)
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
                    # Normalize finite scores to [0, 1] using calibration min/max strictly for threshold solver compatibility.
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
                    method_thr[method_key][sname] = _finite_or_none(op["threshold"])
                    if op["feasible"] and len(te_m):
                        valid_te = np.isfinite(te_sc[te_m])
                        ok = apply_reliability_threshold(t_norm, op) & valid_te
                        method_acc[method_key][te_m] = ok

            # Method E: Uniform random ranking (1 fixed draw for causal mask, analytical expectation for H02)
            rand_scores = rng_rand.random(len(test_idx))
            method_scores["E"] = np.where(preds[test_idx] != 0, rand_scores, np.nan)
            method_acc["E"] = np.zeros(len(test_idx), dtype=bool)

            # Method D (Random Forest) & G1/G2/G3 (M2 variants)
            for side, sname in ((1, "up"), (-1, "down")):
                s_tr = m2_tr_idx[preds[m2_tr_idx] == side]
                s_mv = m2_mv_idx[preds[m2_mv_idx] == side]
                s_th = m2_th_idx[preds[m2_th_idx] == side]
                s_te_local = np.flatnonzero(preds[test_idx] == side)
                s_te = test_idx[s_te_local]
                y_tr = (preds[s_tr] == windows.labels[s_tr]).astype(np.float32)
                y_mv = (preds[s_mv] == windows.labels[s_mv]).astype(np.float32)
                y_th = preds[s_th] == windows.labels[s_th]

                # D: Random Forest
                if len(s_tr) < 10 or len(s_th) < 5:
                    method_status["D"][sname] = "insufficient_samples"
                else:
                    n_rf_fits += 1
                    rf = RandomForestClassifier(
                        n_estimators=200, min_samples_leaf=10, random_state=seed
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
                    method_thr["D"][sname] = _finite_or_none(op["threshold"])
                    if len(s_te):
                        method_scores["D"][s_te_local] = te_p
                        method_acc["D"][s_te_local] = apply_reliability_threshold(
                            te_p, op
                        )

                # G1/G2/G3: M2 CNN-Transformer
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
                        seed=seed,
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
                    method_thr[m_key][sname] = _finite_or_none(op["threshold"])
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
                    "tau_up": dir_thr["tau_up"],
                    "tau_down": dir_thr["tau_down"],
                }
            )

            # Record predictions, outcomes, causal metrics, and ex-post curves.
            te_dates = windows.decision_dates[test_idx]
            te_tgt_dates = windows.target_end_dates[test_idx]
            te_dirs = preds[test_idx]
            te_truth = windows.labels[test_idx]
            te_correct = te_dirs == te_truth

            for i in range(len(test_idx)):
                d_str = str(te_dates[i].date())
                rec = {
                    "seed": seed,
                    "protocol": protocol,
                    "fold_id": fid,
                    "instrument": instrument,
                    "decision_date": d_str,
                    "target_end_date": str(te_tgt_dates[i].date()),
                    "primary_direction": int(te_dirs[i]),
                    "truth": int(te_truth[i]),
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
                # Ex-post curve per side & merged acceptance-weighted.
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

        # Per-seed Economic Diagnostics (SPY / QQQ only; ^GSPC prediction-only)
        seed_econ: dict[str, dict[str, Any]] = {}
        if instrument in {"SPY", "QQQ"} and seed_test_records:
            rec_df = pd.DataFrame(seed_test_records)
            rec_df["decision_ts"] = pd.to_datetime(rec_df["decision_date"])
            start_dt, end_dt = rec_df["decision_ts"].min(), rec_df["decision_ts"].max()
            sub_ohlc = df.loc[(df.index >= start_dt) & (df.index <= end_dt)]
            for m_key, bps in (("A", 0.0), ("A", 10.0), ("G3", 0.0), ("G3", 10.0)):
                sig = pd.Series(0, index=sub_ohlc.index, dtype=np.int8)
                for _, r in rec_df.iterrows():
                    if bool(r[f"acc_{m_key}"]):
                        sig.loc[r["decision_ts"]] = int(r["primary_direction"])
                ev = simulate_fixed_exposure_1x_0x(sub_ohlc, sig, cost_bps=bps)
                seed_econ[f"{m_key}_{int(bps)}bps"] = ev
                econ_rows.append(
                    {
                        "seed": seed,
                        "instrument": instrument,
                        "strategy": f"{m_key}_{int(bps)}bps",
                        "annualized_twr": ev["annualized_twr"],
                        "cumulative_twr": ev["cumulative_twr"],
                        "max_drawdown": ev["max_drawdown"],
                        "avg_exposure": ev["avg_exposure"],
                        "turnover": ev["turnover"],
                        "total_cost": ev["total_cost"],
                        "trades": ev["trades"],
                    }
                )
            bh = simulate_fixed_exposure_1x_0x(
                sub_ohlc,
                pd.Series(0, index=sub_ohlc.index, dtype=np.int8),
                cost_bps=0.0,
            )
            econ_rows.append(
                {
                    "seed": seed,
                    "instrument": instrument,
                    "strategy": f"{instrument}_BH",
                    "annualized_twr": bh["annualized_twr"],
                    "cumulative_twr": bh["cumulative_twr"],
                    "max_drawdown": bh["max_drawdown"],
                    "avg_exposure": bh["avg_exposure"],
                    "turnover": bh["turnover"],
                    "total_cost": bh["total_cost"],
                    "trades": bh["trades"],
                }
            )
            if voo_ohlc is not None:
                vdf = voo_ohlc.sort_index()
                vsub = vdf.loc[(vdf.index >= start_dt) & (vdf.index <= end_dt)]
                if len(vsub) >= 2:
                    vbh = simulate_fixed_exposure_1x_0x(
                        vsub,
                        pd.Series(0, index=vsub.index, dtype=np.int8),
                        cost_bps=0.0,
                    )
                    econ_rows.append(
                        {
                            "seed": seed,
                            "instrument": "VOO",
                            "strategy": "VOO_BH",
                            "annualized_twr": vbh["annualized_twr"],
                            "cumulative_twr": vbh["cumulative_twr"],
                            "max_drawdown": vbh["max_drawdown"],
                            "avg_exposure": vbh["avg_exposure"],
                            "turnover": vbh["turnover"],
                            "total_cost": vbh["total_cost"],
                            "trades": vbh["trades"],
                        }
                    )

        # Statistical Tests H01..H05 (7 primary Bonferroni comparisons)
        alpha_bonf = 0.05 / 7.0
        rec_df = pd.DataFrame(seed_test_records)
        if not rec_df.empty:
            periods = (
                {
                    "research": ("2015-01-01", "2019-12-31"),
                    "historical_oos": ("2020-01-01", "2026-12-31"),
                    "full": ("2015-01-01", "2026-12-31"),
                }
                if protocol == "E3"
                else {protocol.lower(): ("1900-01-01", "2100-01-01")}
            )
            seed_h: dict[str, Any] = {}
            for pname, (ps, pe) in periods.items():
                pdf = rec_df[
                    (rec_df["decision_date"] >= ps) & (rec_df["decision_date"] <= pe)
                ].copy()
                if pdf.empty:
                    continue
                dir_pdf = pdf[pdf["primary_direction"] != 0].copy()
                fids = dir_pdf["fold_id"].to_numpy()
                m1_corr = (
                    (dir_pdf["primary_direction"] == dir_pdf["truth"])
                    .astype(np.float64)
                    .to_numpy()
                )
                always_up = (dir_pdf["truth"] == 1).astype(np.float64).to_numpy()
                p_out: dict[str, Any] = {
                    "H01": paired_within_fold_block_bootstrap(
                        m1_corr - always_up,
                        fids,
                        block_length=7,
                        n_resamples=bootstrap_resamples,
                        seed=bootstrap_seed,
                        alpha=alpha_bonf,
                    ),
                }

                # Helper: ex-post 20% accepted correctness array aligned per fold/side.
                def _expost20_mask(method_key: str, _df=dir_pdf) -> np.ndarray:
                    mask = np.zeros(len(_df), dtype=bool)
                    for (_fid, _side), grp in _df.groupby(
                        ["fold_id", "primary_direction"]
                    ):
                        sc = grp[f"score_{method_key}"].to_numpy(dtype=np.float64)
                        valid = np.flatnonzero(np.isfinite(sc))
                        k = min(math.floor(0.20 * len(grp)), len(valid))
                        if k > 0:
                            ord_idx = valid[
                                np.lexsort((np.arange(len(valid)), -sc[valid]))
                            ][:k]
                            pos = grp.index[ord_idx]
                            mask[_df.index.get_indexer(pos)] = True
                    return mask

                g3_mask = _expost20_mask("G3")
                # H02: G3 vs expected random (E) at same 20% accepted count
                e_exp = np.full(
                    len(dir_pdf), float(m1_corr.mean()) if len(m1_corr) else np.nan
                )
                p_out["H02"] = paired_within_fold_block_bootstrap(
                    (m1_corr - e_exp)[g3_mask],
                    fids[g3_mask],
                    block_length=7,
                    n_resamples=bootstrap_resamples,
                    seed=bootstrap_seed + 1,
                    alpha=alpha_bonf,
                )
                for h_name, ctrl in (
                    ("H03", "B"),
                    ("H04_vs_C", "C"),
                    ("H04_vs_D", "D"),
                    ("H04_vs_F", "F"),
                ):
                    c_mask = _expost20_mask(ctrl)
                    both_dates = g3_mask | c_mask
                    p_out[h_name] = paired_within_fold_block_bootstrap(
                        np.where(g3_mask, m1_corr, 0.0)[both_dates]
                        - np.where(c_mask, m1_corr, 0.0)[both_dates],
                        fids[both_dates],
                        block_length=7,
                        n_resamples=bootstrap_resamples,
                        seed=bootstrap_seed + hash(h_name) % 1000,
                        alpha=alpha_bonf,
                    )
                    p_out[h_name]["n_accepted_g3"] = int(g3_mask.sum())
                    p_out[h_name][f"n_accepted_{ctrl}"] = int(c_mask.sum())
                # H05: causal G3 vs A daily return diff (10 bps)
                if "G3_10bps" in seed_econ and "A_10bps" in seed_econ:
                    g3_ret = pd.Series(
                        seed_econ["G3_10bps"]["daily_returns"],
                        index=seed_econ["G3_10bps"]["dates"],
                    )
                    a_ret = pd.Series(
                        seed_econ["A_10bps"]["daily_returns"],
                        index=seed_econ["A_10bps"]["dates"],
                    )
                    pr_diff = (g3_ret - a_ret).loc[
                        (g3_ret.index >= ps) & (g3_ret.index <= pe)
                    ]
                    p_out["H05"] = paired_within_fold_block_bootstrap(
                        pr_diff.to_numpy(dtype=np.float64) * 252.0,
                        pr_diff.index.year.astype(str).to_numpy(),
                        block_length=7,
                        n_resamples=bootstrap_resamples,
                        seed=bootstrap_seed + 5,
                        alpha=alpha_bonf,
                    )
                else:
                    p_out["H05"] = {
                        "status": "not_applicable",
                        "reason": "prediction_only_instrument",
                    }
                seed_h[pname] = p_out
            h_results[f"seed_{seed}"] = seed_h

    # Write canonical outputs with deterministic ordering.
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
            "predictive_interval_formula": "-(q0.9 - q0.1) / decision_close (R01 approved 80% interval)",
            "risk_cap": risk_cap,
            "minimum_coverage": minimum_coverage,
            "seeds": list(seeds),
            "m2_config": m2_cfg,
            "bootstrap_resamples": bootstrap_resamples,
            "bootstrap_seed": bootstrap_seed,
            "block_lengths": [7, 14, 21, 30],
            "bonferroni_tests": 7,
        },
        "execution_metadata": {
            "python": platform.python_version(),
            "torch": _dist_version("torch"),
            "chronos_forecasting": _dist_version("chronos-forecasting"),
            "scikit_learn": _dist_version("scikit-learn"),
            "device": device,
            "m1_cache_hit": cache_hit,
            "m1_unique_windows": len(needed_positions),
            "n_rf_fits": n_rf_fits,
            "n_m2_fits": n_m2_fits,
        },
        "limitations": [
            "Uses public pretrained amazon/chronos-t5-tiny, NOT the paper's fine-tuned T5-Large checkpoint.",
            "Snapshot point-in-time availability and model pretraining contamination are unverified.",
            "Historical OOS is not prospective out-of-sample validation.",
        ],
    }
    (out / "run.json").write_text(_canonical_json(run_record), encoding="utf-8")

    checksums = {
        name: _sha256_file(out / name)
        for name in (*CANONICAL_FILES, "canonical_hashes.json", "run.json")
    }
    (out / "checksums.json").write_text(_canonical_json(checksums), encoding="utf-8")
    return run_record
