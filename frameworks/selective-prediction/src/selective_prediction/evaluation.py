"""Prediction metrics, independent of any allocation rule."""


def metrics(correct, accepted, true_positive):
    count = len(correct)
    selected = int(accepted.sum())
    return {
        "evaluated": count,
        "accepted": selected,
        "rejected": count - selected,
        "coverage": selected / count if count else None,
        "accuracy": float(correct.mean()) if count else None,
        "precision": float(correct[true_positive].mean())
        if true_positive.any()
        else None,
        "selective_risk": 1 - float(correct[accepted].mean()) if selected else None,
    }


def risk_coverage(correct, scores):
    ranked = correct.loc[scores.sort_values(ascending=False, kind="stable").index]
    count = len(ranked)
    errors = (~ranked).cumsum()
    return [
        {"accepted": k, "coverage": k / count, "risk": float(errors.iloc[k - 1] / k)}
        for k in sorted(
            {max(1, int(count * fraction)) for fraction in (0.1, 0.2, 0.3, 0.5, 1)}
        )
        if count
    ]
