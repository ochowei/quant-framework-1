"""Causal VARD research primitives, separate from native VARD contracts."""

from __future__ import annotations

import hashlib
import json
import multiprocessing
import os
import platform
import subprocess
import sys
import time
import uuid
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pandas as pd

from .data import label_returns, load_prices, mature
from .vard import VardSettings, ablations, estimate, features, rank


def _fit_month_worker(
    args: tuple[
        str,
        str,
        str,
        str,
        str,
        pd.DataFrame,
        pd.DataFrame,
        pd.Index,
        VardSettings,
    ],
) -> tuple[str, dict]:
    (
        checkpoint_path_str,
        fingerprint,
        execution_id,
        month_str,
        cutoff_str,
        training,
        observation,
        columns,
        settings,
    ) = args
    started = datetime.now(UTC).isoformat()
    timer = time.monotonic()
    pred, epistemic, aleatoric = estimate(training, observation, columns, settings)
    evidence = {
        "execution_id": execution_id,
        "target_month": month_str,
        "checkpoint": cutoff_str,
        "training_rows": len(training),
        "started_at": started,
        "finished_at": datetime.now(UTC).isoformat(),
        "elapsed_seconds": time.monotonic() - timer,
        "fit_performed": True,
    }
    payload = {
        "fingerprint": fingerprint,
        "target_month": month_str,
        "checkpoint": cutoff_str,
        "training_rows": len(training),
        "prediction": float(pred),
        "epistemic": float(epistemic),
        "aleatoric": float(aleatoric),
        "evidence": evidence,
    }
    _atomic_json(
        Path(checkpoint_path_str),
        {"payload": payload, "sha256": _canonical_digest(payload)},
    )
    return month_str, payload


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
    analysis: dict | None = None,
    workers: int = 1,
) -> dict:
    """Fit a fresh monthly stream, write separate outcomes and record each actual fit."""
    settings = settings or VardSettings()
    if workers < 1:
        raise ValueError("workers must be positive")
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
    git_result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=Path(__file__).resolve().parent,
        text=True,
        capture_output=True,
        check=False,
    )
    candidate_sha = git_result.stdout.strip() if git_result.returncode == 0 else None
    lockfile = Path(__file__).resolve().parents[2] / "uv.lock"
    config = {
        "execution_id": execution_id,
        "candidate_sha": candidate_sha,
        "framework_lock_sha256": _sha(lockfile) if lockfile.is_file() else None,
        "analysis": analysis,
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
    prior_a, prior_e, prior_vol, predictions, outcomes, fits = [], [], [], [], [], []
    trained_months, cache_hits = 0, 0
    month_schedule = []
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
        month_schedule.append((month, decision, cutoff, training))

    parallel_payloads: dict[str, dict] = {}
    if workers > 1:
        pending_tasks = []
        for month, decision, cutoff, training in month_schedule:
            checkpoint_path = checkpoints / f"month-{month}.json"
            if checkpoint_path.exists() or checkpoint_path.is_symlink():
                continue
            if max_fits is not None and len(pending_tasks) >= max_fits:
                break
            pending_tasks.append(
                (
                    str(checkpoint_path),
                    fingerprint,
                    execution_id,
                    str(month),
                    str(cutoff.date()),
                    training,
                    x.loc[[decision]],
                    x.columns,
                    settings,
                )
            )
        if pending_tasks:
            with ProcessPoolExecutor(
                max_workers=workers,
                mp_context=multiprocessing.get_context("spawn"),
            ) as executor:
                for month_str, payload in executor.map(
                    _fit_month_worker, pending_tasks
                ):
                    parallel_payloads[month_str] = payload

    for month, decision, cutoff, training in month_schedule:
        checkpoint_path = checkpoints / f"month-{month}.json"
        if str(month) in parallel_payloads:
            payload = parallel_payloads[str(month)]
            pred, epistemic, aleatoric = (
                payload["prediction"],
                payload["epistemic"],
                payload["aleatoric"],
            )
            fits.append(payload["evidence"])
            trained_months += 1
        elif checkpoint_path.exists() or checkpoint_path.is_symlink():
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
            _, payload = _fit_month_worker(
                (
                    str(checkpoint_path),
                    fingerprint,
                    execution_id,
                    str(month),
                    str(cutoff.date()),
                    training,
                    x.loc[[decision]],
                    x.columns,
                    settings,
                )
            )
            pred, epistemic, aleatoric = (
                payload["prediction"],
                payload["epistemic"],
                payload["aleatoric"],
            )
            fits.append(payload["evidence"])
            trained_months += 1
        arank = rank(prior_a, aleatoric, settings.rank_window)
        erank = rank(prior_e, epistemic, settings.rank_window)
        vol = float(x.loc[decision, "vol20"])
        vol_rank = rank(prior_vol, vol, settings.rank_window)
        prior_a.append(aleatoric)
        prior_e.append(epistemic)
        prior_vol.append(vol)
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
                "vol20": vol,
                "vol20_rank": vol_rank,
                "historical_train_mean": float(training["actual"].mean()),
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
    canonical_names = ["predictions.csv", "outcomes.csv"]
    if analysis is not None:
        market = pd.read_csv(prices_path, parse_dates=["Date"])
        canonical_names.extend(
            _write_study_analyses(
                output_dir, pred_frame, outcome_frame, market, analysis, settings
            )
        )
    canonical = {name: _sha(output_dir / name) for name in canonical_names}
    if analysis is not None:
        _write_json(output_dir / "canonical_hashes.json", canonical)
    result = {
        "execution_id": execution_id,
        "canonical_hashes": canonical,
        "status": "complete",
        "trained_months": trained_months,
        "checkpoint_cache_hits": cache_hits,
        "total_fit_evidence": len(fits),
        "execution_fingerprint": fingerprint,
        "settings": asdict(settings),
        "analysis": analysis,
        "snapshot": provenance,
        "execution_config": config,
        "command": sys.argv,
        "started_at": fits[0]["started_at"] if fits else None,
        "finished_at": datetime.now(UTC).isoformat(),
    }
    (output_dir / "run.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n"
    )
    if analysis is not None:
        names = canonical_names + [
            "canonical_hashes.json",
            "run.json",
            "fit_evidence.json",
        ]
        _write_json(
            output_dir / "checksums.json",
            {name: _sha(output_dir / name) for name in names},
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
    if ((b & ~a) | (c & ~a) | (d != (b & c)))[valid].any():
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


def _json_safe(value):
    """Convert numeric and date scalars to strict, portable JSON values."""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (float, np.floating)):
        return float(value) if np.isfinite(value) else None
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if value is pd.NA or value is pd.NaT:
        return None
    return value


def _write_json(path: Path, value) -> None:
    path.write_text(
        json.dumps(_json_safe(value), sort_keys=True, indent=2, allow_nan=False) + "\n"
    )


def _safe_ratio(numerator: float, denominator: float) -> float | None:
    return float(numerator / denominator) if denominator else None


def _prediction_metrics(rows: pd.DataFrame) -> dict:
    observed = rows.dropna(subset=["prediction", "actual"]).copy()
    if observed.empty:
        return {"mature_count": 0, "missing_count": len(rows)}
    pred_down = observed["prediction"].to_numpy(dtype=float) < 0
    actual = observed["actual"].to_numpy(dtype=float)
    down = actual < 0
    tp, tn = int((pred_down & down).sum()), int((~pred_down & ~down).sum())
    fp, fn = int((pred_down & ~down).sum()), int((~pred_down & down).sum())
    sensitivity, specificity = _safe_ratio(tp, tp + fn), _safe_ratio(tn, tn + fp)
    denominator = float(np.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn)))
    residual = observed["prediction"].to_numpy(dtype=float) - actual
    baseline = observed["historical_train_mean"].to_numpy(dtype=float)
    sse0 = float(np.sum((actual - baseline) ** 2))
    result = {
        "mature_count": len(observed),
        "missing_count": len(rows) - len(observed),
        "candidate_count": int(pred_down.sum()),
        "down_count": int(down.sum()),
        "accuracy": float(np.mean(pred_down == down)),
        "always_up_accuracy": float(np.mean(~down)),
        "balanced_accuracy": (sensitivity + specificity) / 2
        if sensitivity is not None and specificity is not None
        else None,
        "mcc": _safe_ratio(tp * tn - fp * fn, denominator),
        "mae": float(np.mean(np.abs(residual))),
        "rmse": float(np.sqrt(np.mean(residual**2))),
        "oos_r2": 1 - float(np.sum(residual**2)) / sse0 if sse0 else None,
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "variants": {},
    }
    pred_ranks = observed["prediction"].rank().to_numpy()
    actual_ranks = observed["actual"].rank().to_numpy()
    result["spearman"] = (
        float(np.corrcoef(pred_ranks, actual_ranks)[0, 1])
        if np.std(pred_ranks) > 0 and np.std(actual_ranks) > 0
        else None
    )
    for variant in "ABCD":
        accepted = observed[f"accepted_{variant}"].to_numpy(dtype=bool)
        count = int(accepted.sum())
        hits = int((accepted & down).sum())
        result["variants"][variant] = {
            "accepted": count,
            "candidate_count": int(pred_down.sum()),
            "coverage_all": _safe_ratio(count, len(observed)),
            "coverage_candidate": _safe_ratio(count, int(pred_down.sum())),
            "precision": _safe_ratio(hits, count),
            "recall": _safe_ratio(hits, int(down.sum())),
        }
    return result


def _draw_random_control(
    rows: pd.DataFrame, pool: str, selection: str, *, rng, draws: int
) -> dict:
    observed = rows.dropna(subset=["prediction", "actual"]).copy()
    result = matched_defense_effect(
        observed, pool_column=pool, selected_column=selection
    )
    if not result["accepted_count"]:
        return {**result, "sampled_errors": [], "draws": draws, "diagnostic_only": True}
    observed["_year"] = pd.PeriodIndex(observed["target_month"], freq="M").year
    groups = []
    for _, group in observed.groupby("_year", sort=True):
        eligible = (
            group.loc[group[pool].astype(bool), "actual"].to_numpy(dtype=float) >= 0
        )
        count = int(group[selection].astype(bool).sum())
        if count > len(eligible):
            raise ValueError("matched draw has fewer candidates than selected months")
        if count:
            groups.append((eligible, count))
    sampled = []
    for _ in range(draws):
        error_count = sum(
            int(rng.choice(eligible, size=count, replace=False).sum())
            for eligible, count in groups
        )
        sampled.append(error_count / result["accepted_count"])
    return {
        **result,
        "sampled_errors": sampled,
        "draws": draws,
        "diagnostic_only": True,
    }


def _volatility_control(rows: pd.DataFrame, threshold: float) -> dict:
    observed = rows.dropna(subset=["prediction", "actual"]).copy()
    observed["accepted_vol_causal_threshold"] = observed["accepted_A"].astype(bool) & (
        observed["vol20_rank"] <= threshold
    )
    observed["accepted_vol_matched"] = False
    observed["_year"] = pd.PeriodIndex(observed["target_month"], freq="M").year
    for _, group in observed.groupby("_year", sort=True):
        n = int(group["accepted_D"].astype(bool).sum())
        eligible = group.loc[group["accepted_A"].astype(bool)].dropna(
            subset=["vol20_rank"]
        )
        if n > len(eligible):
            return {
                "status": "inconclusive",
                "reason": "insufficient volatility-ranked candidates",
            }
        if n:
            selected = (
                eligible.sort_values(["vol20_rank", "target_month"], kind="stable")
                .head(n)
                .index
            )
            observed.loc[selected, "accepted_vol_matched"] = True

    def summary(column):
        chosen = observed[column].astype(bool)
        count = int(chosen.sum())
        hits = int((chosen & (observed["actual"] < 0)).sum())
        return {"accepted": count, "precision": _safe_ratio(hits, count)}

    return {
        "status": "complete",
        "rank_source": "preceding monthly vol20 estimates only",
        "causal_threshold": summary("accepted_vol_causal_threshold"),
        "matched_rank": summary("accepted_vol_matched"),
        "matched_rank_note": "post-hoc within-year count matching; not an executable selection rule",
    }


def _economic_diagnostics(rows: pd.DataFrame, market: pd.DataFrame) -> dict:
    observed = rows.dropna(subset=["actual"]).copy()
    decisions = rows[
        ["decision_date", "accepted_A", "accepted_B", "accepted_C", "accepted_D"]
    ]
    required = {"Date", "Open", "Dividends", "Stock Splits"}
    result = {
        "same_close_note": "outcome-based decomposition, not executable performance",
        "next_open_note": "next observed open is a price proxy; index is not directly tradable",
        "variants": {},
    }
    for variant in "ABCD":
        chosen = observed[f"accepted_{variant}"].astype(bool)
        ret = observed.loc[chosen, "actual"].to_numpy(dtype=float)
        avoided = float(0.4 * np.maximum(-ret, 0).sum())
        missed = float(0.4 * np.maximum(ret, 0).sum())
        entry = {
            "avoided_decline": avoided,
            "missed_upside": missed,
            "net_defense_before_cost": avoided - missed,
            "causal_execution": None,
        }
        if required <= set(market.columns) and not decisions.empty:
            events = causal_allocation_diagnostic(market, decisions, variant=variant)
            last_end = (
                pd.to_datetime(rows["target_end"].dropna().iloc[-1])
                if rows["target_end"].notna().any()
                else pd.NaT
            )
            if not events.empty and pd.notna(last_end):
                future = market.loc[pd.to_datetime(market["Date"]) > last_end]
                if not future.empty:
                    terminal = future.iloc[0]
                    terminal_date = pd.Timestamp(terminal["Date"])
                    after_last = market.loc[
                        (
                            pd.to_datetime(market["Date"])
                            > events.iloc[-1]["execution_date"]
                        )
                        & (pd.to_datetime(market["Date"]) <= terminal_date)
                    ]
                    final = events.iloc[-1]
                    terminal_dividend = float(final["shares"]) * float(
                        after_last["Dividends"].sum()
                    )
                    terminal_equity = (
                        float(final["cash"])
                        + terminal_dividend
                        + float(final["shares"]) * float(terminal["Open"])
                    )
                    entry["causal_execution"] = {
                        "status": "complete",
                        "initial_equity": 100.0,
                        "terminal_date": terminal_date.isoformat(),
                        "terminal_equity": terminal_equity,
                        "total_transaction_cost": float(
                            events["transaction_cost"].sum()
                        ),
                        "total_dividends": float(events["dividend_cash"].sum())
                        + terminal_dividend,
                        "events": events.to_dict("records"),
                    }
                else:
                    entry["causal_execution"] = {
                        "status": "inconclusive",
                        "reason": "terminal next-open missing",
                    }
        result["variants"][variant] = entry
    return result


def _write_study_analyses(
    output_dir: Path,
    predictions: pd.DataFrame,
    outcomes: pd.DataFrame,
    market: pd.DataFrame,
    analysis: dict,
    settings: VardSettings,
) -> list[str]:
    periods = analysis.get("periods")
    if not isinstance(periods, dict) or not periods:
        raise ValueError("analysis requires named fixed periods")
    resamples = int(analysis.get("bootstrap_resamples", 10000))
    lengths = tuple(int(x) for x in analysis.get("block_lengths", [6, 3, 12]))
    draws = int(analysis.get("random_control_draws", 1000))
    if resamples < 1 or draws < 1 or not lengths or any(x < 1 for x in lengths):
        raise ValueError("invalid analysis iteration settings")
    threshold_grid = analysis.get("thresholds", [i / 10 for i in range(1, 10)])
    if not isinstance(threshold_grid, list) or not threshold_grid:
        raise ValueError("threshold grid must be a non-empty list")
    selections = []
    for threshold in threshold_grid:
        chosen = selections_from_stream(predictions, threshold=float(threshold))
        chosen.insert(0, "threshold", float(threshold))
        selections.append(chosen)
    pd.concat(selections, ignore_index=True).to_csv(
        output_dir / "selections.csv", index=False, float_format="%.17g"
    )
    rows = predictions.merge(
        outcomes, on=["instrument", "target_month"], how="left", validate="one_to_one"
    )
    hypotheses, metrics, calibration, volatility, controls, paper = (
        {},
        {},
        {},
        {},
        {},
        {},
    )
    rng = np.random.default_rng(int(analysis.get("random_control_seed", 20261219)))
    for name, bounds in sorted(periods.items()):
        if (
            not isinstance(name, str)
            or not isinstance(bounds, list)
            or len(bounds) != 2
        ):
            raise ValueError("invalid named analysis period")
        start, end = map(str, bounds)
        if pd.Period(start, "M") > pd.Period(end, "M"):
            raise ValueError("analysis period start exceeds end")
        part = rows.loc[
            (rows["target_month"] >= start) & (rows["target_month"] <= end)
        ].copy()
        if part.empty:
            hypotheses[name] = None
            metrics[name] = {"mature_count": 0, "missing_count": 0}
            calibration[name] = {"count": 0, "invalid_count": 0}
            volatility[name] = {
                "status": "inconclusive",
                "reason": "no monthly records",
            }
            controls[name] = None
            paper[name] = None
            continue
        hypotheses[name] = evaluate_vard_hypotheses(
            part,
            resamples=resamples,
            block_lengths=lengths,
            seed=int(analysis.get("bootstrap_seed", 20261220)),
        )
        paper[name] = paper_selection_diagnostics(part)
        metrics[name] = _prediction_metrics(part)
        cal = uncertainty_calibration(part)
        for component in ("aleatoric", "epistemic"):
            valid = part.dropna(subset=[component, "prediction", "actual"]).copy()
            error2 = (valid["prediction"] - valid["actual"]) ** 2
            xrank, yrank = valid[component].rank().to_numpy(), error2.rank().to_numpy()
            cal[f"{component}_squared_error_spearman"] = (
                float(np.corrcoef(xrank, yrank)[0, 1])
                if len(valid) > 1 and np.std(xrank) and np.std(yrank)
                else None
            )
        calibration[name] = cal
        volatility[name] = _volatility_control(part, settings.threshold)
        pairs = [
            ("H02", "accepted_A", "accepted_B"),
            ("H03", "accepted_A", "accepted_C"),
            ("H04", "accepted_A", "accepted_D"),
            ("H05_B", "accepted_B", "accepted_D"),
            ("H05_C", "accepted_C", "accepted_D"),
        ]
        controls[name] = {
            key: _draw_random_control(part, pool, selected, rng=rng, draws=draws)
            for key, pool, selected in pairs
        }
    documents = {
        "hypotheses.json": hypotheses,
        "prediction_metrics.json": metrics,
        "calibration.json": calibration,
        "volatility_control.json": volatility,
        "economic_value.json": _economic_diagnostics(rows, market),
        "random_controls.json": controls,
        "paper_diagnostics.json": paper,
    }
    for filename, document in documents.items():
        _write_json(output_dir / filename, document)
    return ["selections.csv", *documents]


def _hypergeometric_tail(
    population: int, hits: int, draws: int, observed: int
) -> float | None:
    import math

    if population <= 0 or not 0 <= hits <= population or not 0 <= draws <= population:
        return None
    if not 0 <= observed <= min(hits, draws):
        return None

    def log_choose(n, k):
        if k < 0 or k > n:
            return float("-inf")
        return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)

    denominator = log_choose(population, draws)
    low, high = max(observed, draws - (population - hits)), min(hits, draws)
    return min(
        1.0,
        sum(
            math.exp(
                log_choose(hits, k)
                + log_choose(population - hits, draws - k)
                - denominator
            )
            for k in range(low, high + 1)
        ),
    )


def _binomial_tail(successes: int, trials: int, probability: float) -> float | None:
    import math

    if trials <= 0 or not 0 <= probability <= 1 or not 0 <= successes <= trials:
        return None
    if probability == 0:
        return float(successes == 0)
    if probability == 1:
        return 1.0
    logp, logq = math.log(probability), math.log1p(-probability)
    return min(
        1.0,
        sum(
            math.exp(
                math.lgamma(trials + 1)
                - math.lgamma(k + 1)
                - math.lgamma(trials - k + 1)
                + k * logp
                + (trials - k) * logq
            )
            for k in range(successes, trials + 1)
        ),
    )


def paper_selection_diagnostics(rows: pd.DataFrame) -> dict:
    """Calculate paper-style finite-sample tests as descriptive diagnostics only."""
    periods = pd.PeriodIndex(rows["target_month"], freq="M")
    if periods.has_duplicates or not periods.is_monotonic_increasing:
        raise ValueError("months must be unique and ordered")
    observed = rows.dropna(subset=["prediction", "actual"]).copy()
    down = observed["actual"].to_numpy(dtype=float) < 0
    a = observed["accepted_A"].to_numpy(dtype=bool)
    b = observed["accepted_B"].to_numpy(dtype=bool)
    c = observed["accepted_C"].to_numpy(dtype=bool)
    d = observed["accepted_D"].to_numpy(dtype=bool)
    if ((b & ~a) | (c & ~a) | (d != (b & c))).any():
        raise ValueError("invalid ablation selection sets")
    false = a & ~down
    groups = {
        "B_only": int((false & ~b & c).sum()),
        "C_only": int((false & b & ~c).sum()),
        "both": int((false & ~b & ~c).sum()),
        "neither": int((false & b & c).sum()),
    }
    n, k, draws, hits = (
        int(a.sum()),
        int((a & down).sum()),
        int(d.sum()),
        int((d & down).sum()),
    )
    conditional = {
        "population": n,
        "population_hits": k,
        "selected": draws,
        "selected_hits": hits,
        "p_value": _hypergeometric_tail(n, k, draws, hits) if draws else None,
    }
    nall, kall = len(observed), int(down.sum())
    binomial, fisher, shifts = {}, {}, {}
    complete = (
        len(observed) == len(rows)
        and len(rows) >= 2
        and periods.equals(pd.period_range(periods[0], periods[-1], freq="M"))
    )
    for variant, mask in (("A", a), ("D", d)):
        selected, successes = int(mask.sum()), int((mask & down).sum())
        binomial[variant] = {
            "selected": selected,
            "hits": successes,
            "p_value": _binomial_tail(successes, selected, kall / nall)
            if nall
            else None,
        }
        fisher[variant] = {
            "p_value": _hypergeometric_tail(nall, kall, selected, successes)
            if selected
            else None
        }
        if not complete:
            shifts[variant] = {
                "p_value": None,
                "rotations": 0,
                "reason": "missing_monthly_outcome",
            }
        elif not selected:
            shifts[variant] = {
                "p_value": None,
                "rotations": nall - 1,
                "reason": "no_selected_defense",
            }
        else:
            greater = sum(
                int((mask & np.roll(down, k)).sum()) >= successes
                for k in range(1, nall)
            )
            shifts[variant] = {
                "p_value": (greater + 1) / nall,
                "rotations": nall - 1,
                "reason": None,
            }
    return {
        "false_defense_groups": groups,
        "conditional_selection": conditional,
        "binomial": binomial,
        "fisher_exact": fisher,
        "circular_shift": shifts,
        "interpretation": "descriptive finite-sample diagnostics; not a substitute for time-series inference",
    }
