"""VARD-specific allocation comparison over realized calendar months."""

import numpy as np
import pandas as pd


def strategy_metrics(predictions):
    rows = predictions.dropna(subset=["actual"]).sort_values("target_month")
    strategies = {
        "Buy and Hold": np.ones(len(rows)),
        "Static 60%": np.full(len(rows), 0.6),
        "MA120": np.where(rows["below_ma120"], 0.6, 1.0),
        **{key: np.where(rows[f"accepted_{key}"], 0.6, 1.0) for key in "ABCD"},
    }
    metrics = []
    for name, weight in strategies.items():
        if not len(weight):
            break
        costs = 0.001 * np.abs(np.diff(weight, prepend=1))
        returns = weight * rows["actual"].to_numpy() - costs
        wealth = np.r_[1.0, np.cumprod(1 + returns)]
        volatility = returns.std(ddof=1) if len(returns) > 1 else np.nan
        defense = weight < 1
        metrics.append(
            {
                "strategy": name,
                "months": len(returns),
                "defense_count": int(defense.sum()),
                "defense_hit_rate": float((rows.loc[defense, "actual"] < 0).mean())
                if defense.any()
                else np.nan,
                "coverage": float(defense.mean()),
                "cagr": float(wealth[-1] ** (12 / len(returns)) - 1),
                "sharpe": float(np.sqrt(12) * returns.mean() / volatility)
                if volatility > 0
                else np.nan,
                "mdd": float((wealth / np.maximum.accumulate(wealth) - 1).min()),
                "transaction_cost": float(costs.sum()),
            }
        )
    return pd.DataFrame(metrics)
