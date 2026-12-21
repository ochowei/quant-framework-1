"""Causal VARD research primitives, separate from native VARD contracts."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from .data import label_returns, load_prices, mature
from .vard import VardSettings, ablations, estimate, features, rank


def selections_from_stream(rows: pd.DataFrame, *, threshold: float) -> pd.DataFrame:
    """Derive all four native selections from the same monthly forecasts."""
    if not 0 <= threshold <= 1:
        raise ValueError("threshold must be between zero and one")
    if rows.duplicated(["instrument", "target_month"]).any():
        raise ValueError("duplicate monthly forecast")
    results = []
    for row in rows.to_dict("records"):
        forecast = float(row["prediction"])
        arank, erank = float(row["aleatoric_rank"]), float(row["epistemic_rank"])
        if not np.isfinite([forecast, arank, erank]).all():
            raise ValueError("forecast and uncertainty ranks must be finite")
        if not (0 <= arank <= 1 and 0 <= erank <= 1):
            raise ValueError("uncertainty ranks must be in [0, 1]")
        choices = ablations(forecast, arank, erank, threshold)
        for variant, accepted in zip("ABCD", choices, strict=True):
            status = (
                "not_a_candidate"
                if forecast >= 0
                else ("accepted" if accepted else "rejected")
            )
            results.append({**row, "variant": variant, "status": status})
    return pd.DataFrame(results)


def matched_defense_effect(
    rows: pd.DataFrame, *, pool_column: str, selected_column: str
) -> dict:
    """Compute annual, accepted-count-matched random expected error exactly."""
    observed = rows.dropna(subset=["actual"]).copy()
    if observed[[pool_column, selected_column]].isna().any(axis=None):
        raise ValueError("missing selection or pool status")
    pool = observed[pool_column].astype(bool)
    selected = observed[selected_column].astype(bool)
    if (selected & ~pool).any():
        raise ValueError("selected records must be in the matching pool")
    if not np.isfinite(observed["actual"].to_numpy(dtype=float)).all():
        raise ValueError("outcomes must be finite")
    observed["_year"] = pd.PeriodIndex(observed["target_month"], freq="M").year
    observed["_pool"] = pool
    observed["_selected"] = selected
    observed["_error"] = observed["actual"] >= 0
    accepted_count = int(selected.sum())
    result = {
        "candidate_count": int(pool.sum()),
        "accepted_count": accepted_count,
        "expected_error": None,
        "selected_error": None,
        "effect": None,
    }
    if not accepted_count:
        return result
    weighted = 0.0
    for _, group in observed.groupby("_year", sort=True):
        n = int(group["_selected"].sum())
        if not n:
            continue
        eligible = group.loc[group["_pool"], "_error"]
        if eligible.empty:
            raise ValueError("accepted count has empty pool")
        weighted += n * float(eligible.mean())
    result["expected_error"] = weighted / accepted_count
    result["selected_error"] = float(
        observed.loc[observed["_selected"], "_error"].mean()
    )
    result["effect"] = result["expected_error"] - result["selected_error"]
    return result


def validate_month_batches(
    batches: list[pd.DataFrame], expected_months: list[str]
) -> None:
    """Fail closed on absent, repeated or unexpected study-month keys."""
    months = [str(m) for batch in batches for m in batch["target_month"]]
    expected = [str(m) for m in expected_months]
    if len(expected) != len(set(expected)) or len(months) != len(set(months)):
        raise ValueError("duplicate monthly key")
    missing, extra = set(expected) - set(months), set(months) - set(expected)
    if missing:
        raise ValueError(f"missing monthly keys: {sorted(missing)}")
    if extra:
        raise ValueError(f"unexpected monthly keys: {sorted(extra)}")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_vard_study(
    prices_path: Path,
    manifest_path: Path,
    output_dir: Path,
    *,
    instrument: str,
    start: str,
    end: str,
    execution_id: str,
    settings: VardSettings | None = None,
    member: str | None = None,
) -> dict:
    """Fit a fresh monthly stream, write separate outcomes and record each actual fit."""
    settings = settings or VardSettings()
    if not execution_id or "/" in execution_id or "\\" in execution_id:
        raise ValueError("invalid execution identifier")
    first, last = pd.Period(start, "M"), pd.Period(end, "M")
    if first > last:
        raise ValueError("start must not exceed end")
    close, provenance = load_prices(
        Path(prices_path), Path(manifest_path), "Close", member
    )
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    x = features(close)
    daily = x.join(
        label_returns(
            close, close.index.searchsorted(close.index + pd.DateOffset(months=1))
        )
    ).dropna(subset=x.columns)
    month_ends = close.index.to_series().groupby(close.index.to_period("M")).last()
    prior_a, prior_e, predictions, outcomes, fits = [], [], [], [], []
    for month in pd.period_range(first - settings.rank_window, last, freq="M"):
        decision = month_ends.get(month - 1)
        if decision is None or decision not in daily.index:
            raise ValueError(f"missing monthly checkpoint for {month}")
        pos = close.index.get_loc(decision)
        if pos < 1:
            raise ValueError("no prior training checkpoint")
        cutoff = close.index[pos - 1]
        training = mature(daily, cutoff)
        if len(training) < settings.min_train_rows:
            raise ValueError(f"insufficient mature labels for {month}")
        started = datetime.now(UTC).isoformat()
        timer = time.monotonic()
        pred, epistemic, aleatoric = estimate(
            training, x.loc[[decision]], x.columns, settings
        )
        fits.append(
            {
                "target_month": str(month),
                "checkpoint": str(cutoff.date()),
                "training_rows": len(training),
                "started_at": started,
                "finished_at": datetime.now(UTC).isoformat(),
                "elapsed_seconds": time.monotonic() - timer,
                "fit_performed": True,
            }
        )
        arank = rank(prior_a, aleatoric, settings.rank_window)
        erank = rank(prior_e, epistemic, settings.rank_window)
        prior_a.append(aleatoric)
        prior_e.append(epistemic)
        if month < first:
            continue
        if not np.isfinite([arank, erank]).all():
            raise ValueError("incomplete rank warmup")
        end_date = month_ends.get(month, pd.NaT)
        completed = month + 1 in month_ends.index and pd.notna(end_date)
        actual = (
            float(close.loc[end_date] / close.loc[decision] - 1) if completed else None
        )
        choices = ablations(pred, arank, erank, settings.threshold)
        predictions.append(
            {
                "instrument": instrument,
                "target_month": str(month),
                "decision_date": str(decision.date()),
                "checkpoint": str(cutoff.date()),
                "training_rows": len(training),
                "prediction": float(pred),
                "aleatoric": float(aleatoric),
                "epistemic": float(epistemic),
                "aleatoric_rank": arank,
                "epistemic_rank": erank,
                **{
                    f"accepted_{v}": bool(a)
                    for v, a in zip("ABCD", choices, strict=True)
                },
            }
        )
        outcomes.append(
            {
                "instrument": instrument,
                "target_month": str(month),
                "target_end": str(end_date.date()) if completed else None,
                "actual": actual,
            }
        )
    pred_frame, outcome_frame = pd.DataFrame(predictions), pd.DataFrame(outcomes)
    validate_month_batches(
        [pred_frame], [str(m) for m in pd.period_range(first, last, freq="M")]
    )
    pred_frame.to_csv(output_dir / "predictions.csv", index=False, float_format="%.17g")
    outcome_frame.to_csv(output_dir / "outcomes.csv", index=False, float_format="%.17g")
    (output_dir / "fit_evidence.json").write_text(
        json.dumps(fits, indent=2, allow_nan=False) + "\n"
    )
    canonical = {
        name: _sha(output_dir / name) for name in ("predictions.csv", "outcomes.csv")
    }
    result = {
        "execution_id": execution_id,
        "canonical_hashes": canonical,
        "trained_months": len(fits),
        "checkpoint_cache_hits": 0,
        "settings": asdict(settings),
        "snapshot": provenance,
    }
    (output_dir / "run.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n"
    )
    return result
