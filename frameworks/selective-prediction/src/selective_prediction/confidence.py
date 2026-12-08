"""Daily moving-window reconstruction of confidence-based selection."""

import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

from .data import label_returns, mature


def features(close):
    returns = close.pct_change()
    return pd.DataFrame(
        {
            **{f"return_{n}": close.pct_change(n) for n in (1, 2, 5, 10, 20)},
            **{f"vol_{n}": returns.rolling(n).std() for n in (5, 20, 60)},
            **{
                f"ma_distance_{n}": close / close.rolling(n).mean() - 1
                for n in (5, 20, 60)
            },
        }
    )


def classifiers(seed):
    return [
        make_pipeline(StandardScaler(), LogisticRegression(random_state=seed)),
        make_pipeline(StandardScaler(), SVC(probability=True, random_state=seed)),
        RandomForestClassifier(n_estimators=100, random_state=seed, n_jobs=1),
        ExtraTreesClassifier(n_estimators=100, random_state=seed, n_jobs=1),
    ]


def select(models, x):
    probabilities = np.stack([model.predict_proba(x) for model in models])
    winner = probabilities.max(axis=2).argmax(axis=0)
    chosen = probabilities[winner, np.arange(len(x))]
    return chosen.argmax(axis=1), chosen.max(axis=1), winner


def confidence(close, instrument, start, end, *, seed=42, quantile=0.9):
    x = features(close)
    labels = label_returns(close, np.arange(1, len(close) + 1))
    daily = x.join(labels).dropna(subset=x.columns)
    evaluation = daily.loc[start:end]
    blocks = []
    for offset in range(0, len(evaluation), 126):
        block = evaluation.iloc[offset : offset + 126]
        checkpoint = block.index[0]
        history = mature(daily.loc[:checkpoint], checkpoint).tail(756)
        if len(history) < 252:
            raise ValueError(
                "Confidence requires at least 252 mature labels before each block"
            )
        calibration = history.iloc[-126:]
        training = mature(history.iloc[:-126], calibration.index[0])
        target = training["actual"].gt(0)
        if target.nunique() != 2:
            raise ValueError("Confidence training requires up and non-up labels")
        models = classifiers(seed)
        for model in models:
            model.fit(training[x.columns], target)
        _, calibration_scores, _ = select(models, calibration[x.columns])
        threshold = float(np.quantile(calibration_scores, quantile))
        prediction, score, winner = select(models, block[x.columns])
        blocks.append(
            block[["target_end", "actual"]].assign(
                instrument=instrument,
                decision_date=block.index,
                target_start=block.index,
                checkpoint=checkpoint,
                prediction=prediction,
                confidence=score,
                model=np.asarray(
                    ["logistic", "svc_rbf", "random_forest", "extra_trees"]
                )[winner],
                threshold=threshold,
                accepted=score >= threshold,
            )
        )
    if not blocks:
        raise ValueError("No daily predictions for the requested period")
    return pd.concat(blocks, ignore_index=True)
