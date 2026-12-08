"""Run either method against a registered snapshot in exploration mode."""

import argparse
import importlib.metadata
import json
import platform
from dataclasses import asdict
from datetime import date
from pathlib import Path

from .confidence import confidence
from .data import load_prices
from .evaluation import metrics, risk_coverage
from .vard import VardSettings, vard
from .vard_strategy import strategy_metrics


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("method", choices=["confidence", "vard"])
    cli.add_argument("--prices", type=Path, required=True)
    cli.add_argument("--manifest", type=Path, required=True)
    cli.add_argument("--member")
    cli.add_argument("--instrument", required=True)
    cli.add_argument("--price-column", default="Close")
    cli.add_argument("--start", type=date.fromisoformat, required=True)
    cli.add_argument("--end", type=date.fromisoformat, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--seed", type=int, default=42)
    cli.add_argument("--quantile", type=float, default=0.9)
    cli.add_argument("--iterations", type=int, default=500)
    cli.add_argument("--ensembles", type=int, default=100)
    cli.add_argument("--threads", type=int, default=1)
    return cli


def main():
    cli = parser()
    args = cli.parse_args()
    if args.start > args.end or not args.instrument.strip():
        cli.error("Require start <= end and a nonempty instrument")
    if not 0 <= args.quantile <= 1:
        cli.error("Quantile must be between zero and one")
    if args.method == "vard" and (
        not 1 <= args.ensembles <= args.iterations // 2 or args.threads < 1
    ):
        cli.error(
            "VARD requires at least two iterations per ensemble and at least one thread"
        )
    if args.output.exists():
        cli.error("Output directory already exists")
    close, provenance = load_prices(
        args.prices, args.manifest, args.price_column, args.member
    )
    start, end = args.start.isoformat(), args.end.isoformat()
    if args.method == "confidence":
        settings = {
            "seed": args.seed,
            "quantile": args.quantile,
            "window": 756,
            "update_sessions": 126,
        }
        rows = confidence(
            close, args.instrument, start, end, seed=args.seed, quantile=args.quantile
        )
    else:
        vard_settings = VardSettings(
            seed=args.seed,
            iterations=args.iterations,
            ensembles=args.ensembles,
            threads=args.threads,
        )
        settings = asdict(vard_settings)
        rows = vard(close, args.instrument, start, end, vard_settings)
    realized = rows.dropna(subset=["actual"])
    if args.method == "confidence":
        positive = realized["prediction"].eq(1)
        correct = positive.eq(realized["actual"].gt(0))
        evaluation = metrics(correct, realized["accepted"], positive)
        evaluation["ex_post_risk_coverage"] = risk_coverage(
            correct, realized["confidence"]
        )
    else:
        positive = realized["prediction"].lt(0)
        correct = positive.eq(realized["actual"].lt(0))
        evaluation = {}
        for variant in "ABCD":
            accepted = realized[f"accepted_{variant}"]
            evaluation[variant] = metrics(correct, accepted, accepted)
            evaluation[variant]["candidate_retention"] = (
                float(accepted.sum() / positive.sum()) if positive.any() else None
            )
    metadata = {
        "mode": "exploration",
        "method": args.method,
        "instrument": args.instrument,
        "requested_period": [start, end],
        "settings": settings,
        "input": provenance,
        "predictions": len(rows),
        "realized": len(realized),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "versions": {
            package: importlib.metadata.version(package)
            for package in (
                "selective-prediction",
                "numpy",
                "pandas",
                "scikit-learn",
                "catboost",
            )
        },
    }
    args.output.mkdir(parents=True, exist_ok=False)
    rows.to_csv(args.output / "predictions.csv", index=False)
    (args.output / "evaluation.json").write_text(
        json.dumps(evaluation, indent=2, allow_nan=False) + "\n"
    )
    (args.output / "run.json").write_text(
        json.dumps(metadata, indent=2, allow_nan=False) + "\n"
    )
    if args.method == "vard":
        strategy_metrics(rows).to_csv(args.output / "strategy.csv", index=False)


if __name__ == "__main__":
    main()
