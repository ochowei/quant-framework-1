"""Monthly VARD predictions and defense decisions."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from catboost import CatBoostRegressor

from .data import label_returns, mature


@dataclass(frozen=True)
class VardSettings:
    iterations: int = 500
    ensembles: int = 100
    depth: int = 6
    learning_rate: float = 0.03
    seed: int = 42
    threads: int = 1
    rank_window: int = 36
    threshold: float = 0.60
    min_train_rows: int = 1000


def features(close):
    daily_return = close.pct_change()
    ma20 = close.rolling(20).mean()
    ma120 = close.rolling(120).mean()
    high = close.rolling(120).max()
    delta = close.diff().to_numpy()
    changes = np.column_stack((np.maximum(delta, 0), np.maximum(-delta, 0)))
    rsi = np.full(len(close), np.nan)
    if len(close) > 14:
        averages = changes[1:15].mean(axis=0)
        for i in range(14, len(close)):
            if i > 14:
                averages = (13 * averages + changes[i]) / 14
            rsi[i] = (
                100 if averages[1] == 0 else 100 - 100 / (1 + averages[0] / averages[1])
            )
    return pd.DataFrame(
        {
            "ret1": daily_return,
            **{
                f"vol{n}": daily_return.rolling(n).std() * np.sqrt(252)
                for n in (5, 20, 60, 120)
            },
            "ma_gap": ma20 / ma120 - 1,
            "rsi14": rsi,
            "dd120": close / high - 1,
            "ma20": ma20,
            "ma120": ma120,
            "rolling_max120": high,
        }
    )


def rank(history, value, window):
    if len(history) < window:
        return np.nan
    return float(np.mean(np.asarray(history[-window:]) <= value))


def ablations(prediction, aleatoric_rank, epistemic_rank, threshold):
    candidate = bool(prediction < 0)
    low_data = bool(aleatoric_rank <= threshold)
    low_knowledge = bool(epistemic_rank <= threshold)
    return (
        candidate,
        candidate and low_data,
        candidate and low_knowledge,
        candidate and low_data and low_knowledge,
    )


def estimate(training, observation, columns, settings):
    model = CatBoostRegressor(
        loss_function="RMSEWithUncertainty",
        posterior_sampling=True,
        iterations=settings.iterations,
        depth=settings.depth,
        learning_rate=settings.learning_rate,
        random_seed=settings.seed,
        thread_count=settings.threads,
        verbose=False,
        allow_writing_files=False,
    )
    model.fit(training[columns], training["actual"])
    (result,) = model.virtual_ensembles_predict(
        observation,
        prediction_type="TotalUncertainty",
        virtual_ensembles_count=settings.ensembles,
    )
    if not np.isfinite(result).all() or (result[1:] < 0).any():
        raise ValueError("CatBoost returned invalid uncertainty estimates")
    return result


def vard(close, instrument, start, end, settings=VardSettings()):
    x = features(close)
    calendar_targets = close.index + pd.DateOffset(months=1)
    daily = x.join(
        label_returns(close, close.index.searchsorted(calendar_targets))
    ).dropna(subset=x.columns)
    months = close.index.to_period("M")
    month_ends = close.index.to_series().groupby(months).last()
    start_month, end_month = pd.Period(start, "M"), pd.Period(end, "M")
    prior_data, prior_knowledge, records = [], [], []
    for month in pd.period_range(
        start_month - settings.rank_window, end_month, freq="M"
    ):
        decision = month_ends.get(month - 1)
        if decision is None or decision not in daily.index:
            if month >= start_month:
                raise ValueError(f"VARD is missing a monthly checkpoint for {month}")
            continue
        cutoff = close.index[close.index.get_loc(decision) - 1]
        training = mature(daily, cutoff)
        if len(training) < settings.min_train_rows:
            if month >= start_month:
                raise ValueError(
                    f"VARD has insufficient mature training labels for {month}"
                )
            continue
        prediction, epistemic, aleatoric = estimate(
            training, x.loc[[decision]], x.columns, settings
        )
        data_rank = rank(prior_data, aleatoric, settings.rank_window)
        knowledge_rank = rank(prior_knowledge, epistemic, settings.rank_window)
        prior_data.append(aleatoric)
        prior_knowledge.append(epistemic)
        if month < start_month:
            continue
        if not np.isfinite([data_rank, knowledge_rank]).all():
            raise ValueError(
                "VARD requires a full prior uncertainty window before evaluation"
            )
        target_end = month_ends.get(month, pd.NaT)
        # A following session in a new month confirms that this month is closed.
        completed = month + 1 in month_ends.index
        actual = (
            close.loc[target_end] / close.loc[decision] - 1
            if completed and pd.notna(target_end)
            else np.nan
        )
        choices = ablations(prediction, data_rank, knowledge_rank, settings.threshold)
        records.append(
            {
                "instrument": instrument,
                "decision_date": decision,
                "target_start": decision,
                "target_month": str(month),
                "target_end": target_end if completed else pd.NaT,
                "checkpoint": cutoff,
                "training_rows": len(training),
                "prediction": prediction,
                "actual": actual,
                "aleatoric": aleatoric,
                "epistemic": epistemic,
                "aleatoric_rank": data_rank,
                "epistemic_rank": knowledge_rank,
                "accepted": choices[-1],
                **{
                    f"accepted_{key}": value
                    for key, value in zip("ABCD", choices, strict=True)
                },
                "below_ma120": close.loc[decision] <= x.loc[decision, "ma120"],
            }
        )
    if not records:
        raise ValueError("No monthly predictions for the requested period")
    return pd.DataFrame(records)
