"""Causal VARD research primitives, separate from native VARD contracts."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import time
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from importlib.metadata import version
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


def _canonical_digest(value: object) -> str:
    raw = json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def _atomic_json(path: Path, value: object) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(
                value, handle, sort_keys=True, separators=(",", ":"), allow_nan=False
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_checkpoint(path: Path, fingerprint: str, expected_month: str) -> dict:
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError("unsafe checkpoint path")
        item = json.loads(path.read_text())
        payload = item["payload"]
        if (
            item["sha256"] != _canonical_digest(payload)
            or payload["fingerprint"] != fingerprint
            or payload["target_month"] != expected_month
            or payload["evidence"]["fit_performed"] is not True
        ):
            raise ValueError("checkpoint integrity or identity mismatch")
        values = np.array(
            [payload["prediction"], payload["epistemic"], payload["aleatoric"]],
            dtype=float,
        )
        if not np.isfinite(values).all() or (values[1:] < 0).any():
            raise ValueError("checkpoint has invalid prediction values")
        return payload
    except (ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid checkpoint for {expected_month}: {error}") from error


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
    resume: bool = False,
    max_fits: int | None = None,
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
    if max_fits is not None and max_fits < 1:
        raise ValueError("max_fits must be positive")
    output_dir = Path(output_dir)
    settings_data = asdict(settings)
    config = {
        "execution_id": execution_id,
        "instrument": instrument,
        "start": str(first),
        "end": str(last),
        "settings": settings_data,
        "member": member,
        "input_sha256": provenance["input_digest"],
        "manifest_sha256": _sha(Path(manifest_path)),
        "code_sha256": {
            path.name: _sha(path)
            for path in (
                Path(__file__),
                Path(__file__).with_name("vard.py"),
                Path(__file__).with_name("data.py"),
            )
        },
        "python": platform.python_version(),
        "catboost": version("catboost"),
        "numpy": np.__version__,
        "pandas": pd.__version__,
    }
    fingerprint = _canonical_digest(config)
    state_path = output_dir / "execution-state.json"
    checkpoints = output_dir / "checkpoints"
    if resume:
        try:
            if (
                output_dir.is_symlink()
                or state_path.is_symlink()
                or checkpoints.is_symlink()
            ):
                raise ValueError("unsafe checkpoint paths")
            state = json.loads(state_path.read_text())
            if state.get("fingerprint") != fingerprint or state.get("config") != config:
                raise ValueError("execution fingerprint mismatch")
            if (output_dir / "run.json").exists():
                raise ValueError("execution is already complete")
            if not checkpoints.is_dir():
                raise ValueError("checkpoint directory is absent")
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"invalid checkpoint state: {error}") from error
    else:
        output_dir.mkdir(parents=True, exist_ok=False)
        checkpoints.mkdir()
        _atomic_json(
            state_path, {"version": 1, "fingerprint": fingerprint, "config": config}
        )
    expected_fits = [
        str(month)
        for month in pd.period_range(first - settings.rank_window, last, freq="M")
    ]
    found = sorted(path.name for path in checkpoints.glob("month-*.json"))
    if found != [f"month-{month}.json" for month in expected_fits[: len(found)]]:
        raise ValueError("checkpoint months are missing, repeated, or unexpected")
    x = features(close)
    daily = x.join(
        label_returns(
            close, close.index.searchsorted(close.index + pd.DateOffset(months=1))
        )
    ).dropna(subset=x.columns)
    month_ends = close.index.to_series().groupby(close.index.to_period("M")).last()
    prior_a, prior_e, predictions, outcomes, fits = [], [], [], [], []
    trained_months, cache_hits = 0, 0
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
        checkpoint_path = checkpoints / f"month-{month}.json"
        if checkpoint_path.exists() or checkpoint_path.is_symlink():
            payload = _read_checkpoint(checkpoint_path, fingerprint, str(month))
            if (
                payload["checkpoint"] != str(cutoff.date())
                or payload["training_rows"] != len(training)
                or payload["evidence"].get("execution_id") != execution_id
            ):
                raise ValueError(f"checkpoint metadata mismatch for {month}")
            pred, epistemic, aleatoric = (
                payload["prediction"],
                payload["epistemic"],
                payload["aleatoric"],
            )
            fits.append(payload["evidence"])
            cache_hits += 1
        else:
            if max_fits is not None and trained_months >= max_fits:
                return {
                    "status": "incomplete",
                    "execution_id": execution_id,
                    "trained_months": trained_months,
                    "checkpoint_cache_hits": cache_hits,
                }
            started = datetime.now(UTC).isoformat()
            timer = time.monotonic()
            pred, epistemic, aleatoric = estimate(
                training, x.loc[[decision]], x.columns, settings
            )
            evidence = {
                "execution_id": execution_id,
                "target_month": str(month),
                "checkpoint": str(cutoff.date()),
                "training_rows": len(training),
                "started_at": started,
                "finished_at": datetime.now(UTC).isoformat(),
                "elapsed_seconds": time.monotonic() - timer,
                "fit_performed": True,
            }
            payload = {
                "fingerprint": fingerprint,
                "target_month": str(month),
                "checkpoint": str(cutoff.date()),
                "training_rows": len(training),
                "prediction": float(pred),
                "epistemic": float(epistemic),
                "aleatoric": float(aleatoric),
                "evidence": evidence,
            }
            _atomic_json(
                checkpoint_path,
                {"payload": payload, "sha256": _canonical_digest(payload)},
            )
            fits.append(evidence)
            trained_months += 1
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
        "status": "complete",
        "trained_months": trained_months,
        "checkpoint_cache_hits": cache_hits,
        "total_fit_evidence": len(fits),
        "execution_fingerprint": fingerprint,
        "settings": asdict(settings),
        "snapshot": provenance,
    }
    (output_dir / "run.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n"
    )
    return result


def _sample_effects(records: pd.DataFrame, indices: np.ndarray) -> list[float]:
    """Evaluate six paired estimands, preserving original calendar-year identities."""
    sampled = records.iloc[indices]
    valid = sampled["prediction"].notna() & sampled["actual"].notna()
    sampled = sampled.loc[valid]
    if sampled.empty:
        return [np.nan] * 6
    y = sampled["actual"].to_numpy(dtype=float)
    p = sampled["prediction"].to_numpy(dtype=float)
    h01 = float(np.mean((p < 0) == (y < 0)) - np.mean(y >= 0))
    output = [h01]
    for pool, selected in (("A", "B"), ("A", "C"), ("A", "D"), ("B", "D"), ("C", "D")):
        effect = matched_defense_effect(
            sampled,
            pool_column=f"accepted_{pool}",
            selected_column=f"accepted_{selected}",
        )
        output.append(np.nan if effect["effect"] is None else effect["effect"])
    return output


def _prepare_effect_arrays(records: pd.DataFrame) -> tuple[np.ndarray, ...]:
    """Precompute complete-month arrays, retaining year identity across resamples."""
    prediction = pd.to_numeric(records["prediction"], errors="coerce").to_numpy(float)
    actual = pd.to_numeric(records["actual"], errors="coerce").to_numpy(float)
    valid = np.isfinite(prediction) & np.isfinite(actual)
    columns = [f"accepted_{variant}" for variant in "ABCD"]
    if records.loc[valid, columns].isna().any(axis=None):
        raise ValueError("missing selection status for mature prediction")
    selected = [
        records[column].fillna(False).to_numpy(dtype=bool) for column in columns
    ]
    a, b, c, d = selected
    if ((b & ~a) | (c & ~a) | (d & ~(b & c)))[valid].any():
        raise ValueError("VARD selection sets are inconsistent")
    years = pd.PeriodIndex(records["target_month"], freq="M").year
    year_codes, _ = pd.factorize(years, sort=True)
    return (prediction, actual, valid, year_codes, *selected)


def _sample_effects_fast(
    arrays: tuple[np.ndarray, ...], indices: np.ndarray
) -> list[float]:
    prediction, actual, valid, years, *selected = (item[indices] for item in arrays)
    if not valid.any():
        return [np.nan] * 6
    prediction, actual, years = prediction[valid], actual[valid], years[valid]
    a, b, c, d = (item[valid] for item in selected)
    error = actual >= 0
    h01 = float(np.mean((prediction < 0) == (actual < 0)) - np.mean(actual >= 0))
    result = [h01]
    for pool, chosen in ((a, b), (a, c), (a, d), (b, d), (c, d)):
        accepted = int(chosen.sum())
        if not accepted:
            result.append(np.nan)
            continue
        n_pool = np.bincount(years, weights=pool.astype(float))
        pool_errors = np.bincount(years, weights=(pool & error).astype(float))
        n_selected = np.bincount(years, weights=chosen.astype(float))
        occupied = n_selected > 0
        if (n_pool[occupied] == 0).any():
            raise ValueError("accepted count has empty pool")
        expected = (
            np.sum(n_selected[occupied] * pool_errors[occupied] / n_pool[occupied])
            / accepted
        )
        result.append(float(expected - np.mean(error[chosen])))
    return result


def evaluate_vard_hypotheses(
    records: pd.DataFrame,
    *,
    resamples: int = 10000,
    block_lengths: tuple[int, ...] = (6, 3, 12),
    seed: int = 20261220,
    min_months: int = 120,
    min_candidates: int = 60,
    min_accepted: int = 30,
    min_years: int = 10,
) -> dict:
    """Paired circular month-block bootstrap with annually matched controls."""
    if (
        resamples <= 0
        or not block_lengths
        or any(length <= 0 for length in block_lengths)
    ):
        raise ValueError("invalid bootstrap configuration")
    if records.empty:
        raise ValueError("complete monthly records are required")
    periods = pd.PeriodIndex(records["target_month"], freq="M")
    if periods.has_duplicates or not periods.is_monotonic_increasing:
        raise ValueError("months must be unique and ordered")
    if not periods.equals(pd.period_range(periods[0], periods[-1], freq="M")):
        raise ValueError("missing months must remain explicit records")
    n = len(records)
    arrays = _prepare_effect_arrays(records)
    point = _sample_effects_fast(arrays, np.arange(n))
    observed = records.loc[records["prediction"].notna() & records["actual"].notna()]
    bootstrap = {length: np.full((resamples, 6), np.nan) for length in block_lengths}
    rng = np.random.default_rng(seed)
    for length in block_lengths:
        blocks = (n + length - 1) // length
        for k in range(resamples):
            starts = rng.integers(0, n, size=blocks)
            idx = ((starts[:, None] + np.arange(length)) % n).ravel()[:n]
            bootstrap[length][k] = _sample_effects_fast(arrays, idx)
    primary = block_lengths[0]
    labels = ("H01", "H02", "H03", "H04", "H05_B", "H05_C")
    output = {}
    for j, label in enumerate(labels):
        if j == 0:
            count_ok = len(observed) >= min_months
            materiality = 0.02
        else:
            target = ("B", "C", "D", "D", "D")[j - 1]
            selected = observed.loc[observed[f"accepted_{target}"].astype(bool)]
            count_ok = (
                int(observed["accepted_A"].astype(bool).sum()) >= min_candidates
                and len(selected) >= min_accepted
                and pd.PeriodIndex(selected["target_month"], freq="M").year.nunique()
                >= min_years
            )
            materiality = 0.10
        sens = {}
        for length, values in bootstrap.items():
            finite = values[:, j][np.isfinite(values[:, j])]
            invalid = 1 - len(finite) / resamples
            ci99 = np.percentile(finite, [0.5, 99.5]).tolist() if len(finite) else None
            ci95 = np.percentile(finite, [2.5, 97.5]).tolist() if len(finite) else None
            sens[str(length)] = {
                "ci99": ci99,
                "ci95": ci95,
                "invalid_fraction": invalid,
            }
        main = sens[str(primary)]
        value = float(point[j]) if np.isfinite(point[j]) else None
        status = "inconclusive"
        if (
            count_ok
            and value is not None
            and main["invalid_fraction"] <= 0.05
            and main["ci99"] is not None
        ):
            if main["ci99"][0] > 0 and value >= materiality:
                status = "supported"
            elif main["ci99"][1] <= 0:
                status = "no_positive_evidence"
        output[label] = {
            "estimate": value,
            "status": status,
            **main,
            "sensitivity": sens,
            "mature_count": len(observed),
        }
    left, right = output.pop("H05_B"), output.pop("H05_C")
    h05status = (
        "no_positive_evidence"
        if "no_positive_evidence" in (left["status"], right["status"])
        else "supported"
        if left["status"] == right["status"] == "supported"
        else "inconclusive"
    )
    output["H05"] = {"status": h05status, "versus_B": left, "versus_C": right}
    return output


def uncertainty_calibration(records: pd.DataFrame) -> dict:
    """Gaussian diagnostic using total predictive variance, not standard deviation."""
    import math
    from statistics import NormalDist

    frame = records.dropna(subset=["prediction", "actual", "aleatoric", "epistemic"])
    normal = NormalDist()
    samples = []
    for row in frame.itertuples(index=False):
        mu, y, a, e = map(
            float, (row.prediction, row.actual, row.aleatoric, row.epistemic)
        )
        if not np.isfinite([mu, y, a, e]).all() or a < 0 or e < 0 or a + e <= 0:
            continue
        sigma = math.sqrt(a + e)
        z = (y - mu) / sigma
        cdf = normal.cdf(z)
        pdf = math.exp(-0.5 * z * z) / math.sqrt(2 * math.pi)
        down_probability = normal.cdf(-mu / sigma)
        entry = {
            "nll": 0.5 * (math.log(2 * math.pi * sigma * sigma) + z * z),
            "brier": (down_probability - float(y < 0)) ** 2,
            "crps": sigma * (z * (2 * cdf - 1) + 2 * pdf - 1 / math.sqrt(math.pi)),
        }
        for level in (50, 80, 95):
            quantile = normal.inv_cdf((1 + level / 100) / 2)
            entry[f"coverage_{level}"] = float(abs(z) <= quantile)
            entry[f"width_{level}"] = 2 * quantile * sigma
        samples.append(entry)
    if not samples:
        return {"count": 0, "invalid_count": len(records)}
    metrics = pd.DataFrame(samples).mean().to_dict()
    return {
        "count": len(samples),
        "invalid_count": len(records) - len(samples),
        **metrics,
    }


def causal_allocation_diagnostic(
    market: pd.DataFrame,
    decisions: pd.DataFrame,
    *,
    variant: str = "D",
    cost_rate: float = 0.001,
) -> pd.DataFrame:
    """Illustrate fixed 60/100 targets at the first observed open after each signal."""
    if variant not in "ABCD" or len(variant) != 1 or not 0 <= cost_rate < 1:
        raise ValueError("invalid variant or transaction cost")
    prices = market.copy()
    prices["Date"] = pd.to_datetime(prices["Date"])
    prices = prices.set_index("Date")
    if prices.index.has_duplicates or not prices.index.is_monotonic_increasing:
        raise ValueError("market dates must be unique and ordered")
    if not np.isfinite(prices["Open"]).all() or (prices["Open"] <= 0).any():
        raise ValueError("open prices must be finite and positive")
    if (prices["Stock Splits"] != 0).any():
        raise ValueError("split events require verified adjustment semantics")
    if not np.isfinite(prices["Dividends"]).all() or (prices["Dividends"] < 0).any():
        raise ValueError("dividend cash must be finite and nonnegative")
    decisions = decisions.copy()
    decisions["decision_date"] = pd.to_datetime(decisions["decision_date"])
    if (
        decisions["decision_date"].duplicated().any()
        or not decisions["decision_date"].is_monotonic_increasing
    ):
        raise ValueError("decision dates must be unique and ordered")
    cash, shares, previous_pos, outputs = 0.0, None, None, []
    for row in decisions.itertuples(index=False):
        date = row.decision_date
        if date not in prices.index:
            raise ValueError("signal date is absent from market sessions")
        pos = prices.index.get_loc(date) + 1
        if pos >= len(prices):
            raise ValueError("next-session execution price is missing")
        price = float(prices.iloc[pos]["Open"])
        if shares is None:
            shares = 100.0 / price
        dividends = 0.0
        if previous_pos is not None:
            dividends = shares * float(
                prices.iloc[previous_pos + 1 : pos + 1]["Dividends"].sum()
            )
            cash += dividends
        old_position = shares * price
        equity = cash + old_position
        target = 0.6 if bool(getattr(row, f"accepted_{variant}")) else 1.0
        if target * equity >= old_position:
            new_position = (
                target * (equity + cost_rate * old_position) / (1 + target * cost_rate)
            )
        else:
            new_position = (
                target * (equity - cost_rate * old_position) / (1 - target * cost_rate)
            )
        turnover = abs(new_position - old_position)
        cost = cost_rate * turnover
        cash = equity - cost - new_position
        shares = new_position / price
        outputs.append(
            {
                "decision_date": date,
                "execution_date": prices.index[pos],
                "target_weight": target,
                "trade_notional": turnover,
                "transaction_cost": cost,
                "dividend_cash": dividends,
                "equity": equity - cost,
                "cash": cash,
                "shares": shares,
            }
        )
        previous_pos = pos
    return pd.DataFrame(outputs)
