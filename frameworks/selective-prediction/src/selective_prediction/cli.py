"""Run a selective prediction workflow against a registered snapshot in exploration mode."""

import argparse
import hashlib
import importlib.metadata
import json
import platform
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

from .confidence import confidence
from .data import load_prices, market_data_from_verified_prices
from .evaluation import metrics, risk_coverage
from .shmm import METHOD_IDS, ShmmSettings, evaluate_shmm, shmm
from .shmm_batching import run_shmm_batched
from .strategy import vard_metrics_from_contract
from .vard import VardSettings, vard


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "method",
        choices=[
            "confidence",
            "vard",
            "shmm",
            "two-stage",
            "always-up",
            "regime-allocation",
            "periodic-rebalance",
            "volatility-targeting",
            "gradual-sma",
            "confidence-pilot",
            "shmm-study",
            "vard-study",
            "two-stage-study",
        ],
    )
    cli.add_argument("--prices", type=Path)
    cli.add_argument("--manifest", type=Path)
    cli.add_argument("--member")
    cli.add_argument("--instrument")
    cli.add_argument("--price-column", default="Close")
    cli.add_argument("--execution-price-column", default="Open")
    cli.add_argument("--dataset-id")
    cli.add_argument("--calendar", type=Path)
    cli.add_argument("--calendar-sha256")
    cli.add_argument("--corporate-actions", type=Path)
    cli.add_argument("--corporate-actions-sha256")
    cli.add_argument("--calendar-mode", choices=["explicit", "observed_union"])
    cli.add_argument("--timezone", default="America/New_York")
    cli.add_argument("--price-unit")
    cli.add_argument("--adjustment-semantics")
    cli.add_argument(
        "--signal-split-mode", choices=["legacy", "raw_split_aware"], default="legacy"
    )
    cli.add_argument("--initial-capital", type=float, default=100000)
    cli.add_argument("--currency", default="USD")
    cli.add_argument("--fee-bps", type=float, default=0)
    cli.add_argument("--buy-fee-bps", type=float)
    cli.add_argument("--sell-fee-bps", type=float)
    cli.add_argument("--min-fee", type=float, default=0.0)
    cli.add_argument("--sell-tax-bps", type=float, default=0.0)
    cli.add_argument("--slippage-bps", type=float, default=0.0)
    cli.add_argument("--risk-free-rate", type=float, default=0)
    cli.add_argument("--start", type=date.fromisoformat)
    cli.add_argument("--end", type=date.fromisoformat)
    cli.add_argument("--research-start", type=date.fromisoformat)
    cli.add_argument("--research-end", type=date.fromisoformat)
    cli.add_argument("--sample-start", type=date.fromisoformat)
    cli.add_argument(
        "--study-mode",
        choices=["spy_validation", "gspc_causal"],
        default="spy_validation",
    )
    cli.add_argument("--workers", type=int, default=1)
    cli.add_argument("--checkpoint-dir", type=Path)
    cli.add_argument("--freeze-record", type=Path)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--signal-prices", type=Path)
    cli.add_argument("--signal-manifest", type=Path)
    cli.add_argument("--signal-member")
    cli.add_argument("--signal-instrument")
    cli.add_argument("--base-prices", type=Path)
    cli.add_argument("--base-manifest", type=Path)
    cli.add_argument("--base-member")
    cli.add_argument("--base-instrument")
    cli.add_argument("--leveraged-prices", type=Path)
    cli.add_argument("--leveraged-manifest", type=Path)
    cli.add_argument("--leveraged-member")
    cli.add_argument("--leveraged-instrument")
    cli.add_argument("--sma-windows", type=int, nargs="+", default=[10, 250])
    cli.add_argument("--buffer-pct", type=float, default=0.02)
    cli.add_argument("--regime-weights-json")
    cli.add_argument(
        "--include-static-allocations",
        action="store_true",
        help="Add independently funded 75/25, 50/50 and 25/75 B&H baselines",
    )
    cli.add_argument("--allocations", nargs="+")
    cli.add_argument(
        "--rebalance-frequencies",
        nargs="+",
        choices=["none", "monthly", "quarterly", "semiannual", "annual"],
    )
    cli.add_argument(
        "--rebalance-timing",
        choices=["auto", "period_end_close", "causal_period_boundary"],
        default="auto",
    )
    cli.add_argument("--rebalance-tolerance", type=float, default=0.0)
    cli.add_argument("--target-volatilities", type=float, nargs="+")
    cli.add_argument("--lookback-windows", type=int, nargs="+")
    cli.add_argument(
        "--vt-frequencies",
        nargs="+",
        choices=["weekly", "monthly"],
    )
    cli.add_argument("--gsa-sma-pairs", nargs="+")
    cli.add_argument("--gsa-bandwidths", type=float, nargs="+")
    cli.add_argument(
        "--gsa-policies",
        nargs="+",
        choices=["gradual", "discrete"],
    )
    cli.add_argument(
        "--gsa-frequencies",
        nargs="+",
        choices=["daily", "weekly", "monthly"],
    )
    cli.add_argument("--leverage-multiple", type=float, default=2.0)
    cli.add_argument("--contribution-amount", type=float, default=0.0)
    cli.add_argument("--contribution-day", type=int, default=1)
    cli.add_argument(
        "--non-trading-day-rule",
        choices=["next_trading_day", "previous_trading_day", "skip"],
        default="next_trading_day",
    )
    cli.add_argument(
        "--dividend-mode",
        choices=["none", "cash", "reinvest"],
        default="none",
    )
    cli.add_argument("--apply-splits", action="store_true")
    cli.add_argument(
        "--config",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "config" / "two-stage.yaml",
    )
    cli.add_argument("--device", default="cpu")
    cli.add_argument("--seed", type=int)
    cli.add_argument("--random-control-draws", type=int, default=1000)
    cli.add_argument("--random-control-seed", type=int, default=20261219)
    cli.add_argument("--bootstrap-resamples", type=int, default=5000)
    cli.add_argument("--bootstrap-seed", type=int, default=20261220)
    cli.add_argument("--primary-block-length", type=int, default=20)
    cli.add_argument("--quantile", type=float, default=0.9)
    cli.add_argument("--iterations", type=int, default=500)
    cli.add_argument("--ensembles", type=int, default=100)
    cli.add_argument("--threads", type=int, default=1)
    cli.add_argument("--methods", nargs="+", choices=METHOD_IDS, default=METHOD_IDS)
    cli.add_argument("--training-window", type=int, default=2000)
    cli.add_argument("--test-window", type=int, default=50)
    cli.add_argument("--hidden-states", type=int, default=5)
    cli.add_argument("--observation-length", type=int, default=3)
    cli.add_argument("--ambiguity-hidden-states", type=int, default=8)
    cli.add_argument("--ambiguity-sequence-length", type=int, default=5)
    cli.add_argument("--restarts", type=int, default=10)
    cli.add_argument("--max-iter", type=int, default=100)
    cli.add_argument("--rejection-bound", type=float, default=0.9)
    cli.add_argument("--rr-visit-bound", type=float, default=0.1)
    cli.add_argument("--rr-max-refinements", type=int, default=50)
    cli.add_argument("--rr-approximation-depth", type=int, default=2)
    cli.add_argument(
        "--batch-folds",
        type=int,
        help="Run sHMM in this many original walk-forward folds per checkpoint",
    )
    cli.add_argument(
        "--resume",
        action="store_true",
        help="Resume an incomplete batched sHMM run in the existing output directory",
    )
    cli.add_argument(
        "--max-batches",
        type=int,
        help="Stop after this many batches while keeping the checkpoint resumable",
    )
    cli.add_argument("--start-month")
    cli.add_argument("--end-month")
    cli.add_argument("--execution-id")
    cli.add_argument("--analysis-json")
    cli.add_argument("--max-fits", type=int)
    cli.add_argument("--depth", type=int, default=6)
    cli.add_argument("--learning-rate", type=float, default=0.03)
    cli.add_argument("--rank-window", type=int, default=36)
    cli.add_argument("--threshold", type=float, default=0.60)
    cli.add_argument("--min-train-rows", type=int, default=1000)
    return cli


def main():
    cli = parser()
    args = cli.parse_args()
    if args.method == "regime-allocation":
        required_regime = (
            "signal_prices",
            "signal_manifest",
            "signal_instrument",
            "base_prices",
            "base_manifest",
            "base_instrument",
            "leveraged_prices",
            "leveraged_manifest",
            "leveraged_instrument",
            "start",
            "end",
        )
        missing = [
            f"--{name.replace('_', '-')}"
            for name in required_regime
            if getattr(args, name) is None
        ]
        if missing:
            cli.error(f"regime-allocation requires: {', '.join(missing)}")
        from .regime_runner import run_from_cli_args

        try:
            summary = run_from_cli_args(args, command=sys.argv)
        except (KeyError, TypeError, ValueError, OSError, OverflowError) as error:
            cli.error(str(error))
        print(json.dumps(summary, indent=2, allow_nan=False))
        return
    if args.method == "periodic-rebalance":
        required_rebalance = (
            "base_prices",
            "base_manifest",
            "base_instrument",
            "leveraged_prices",
            "leveraged_manifest",
            "leveraged_instrument",
            "start",
            "end",
        )
        missing = [
            f"--{name.replace('_', '-')}"
            for name in required_rebalance
            if getattr(args, name) is None
        ]
        if missing:
            cli.error(f"periodic-rebalance requires: {', '.join(missing)}")
        from .rebalance_runner import run_from_cli_args

        try:
            summary = run_from_cli_args(args, command=sys.argv)
        except (KeyError, TypeError, ValueError, OSError, OverflowError) as error:
            cli.error(str(error))
        print(json.dumps(summary, indent=2, allow_nan=False))
        return
    if args.method == "volatility-targeting":
        required_vt = (
            "base_prices",
            "base_manifest",
            "base_instrument",
            "leveraged_prices",
            "leveraged_manifest",
            "leveraged_instrument",
            "start",
            "end",
        )
        missing = [
            f"--{name.replace('_', '-')}"
            for name in required_vt
            if getattr(args, name) is None
        ]
        if missing:
            cli.error(f"volatility-targeting requires: {', '.join(missing)}")
        from .volatility_targeting_runner import run_from_cli_args

        try:
            summary = run_from_cli_args(args, command=sys.argv)
        except (KeyError, TypeError, ValueError, OSError, OverflowError) as error:
            cli.error(str(error))
        print(json.dumps(summary, indent=2, allow_nan=False))
        return
    if args.method == "gradual-sma":
        required_gsa = (
            "base_prices",
            "base_manifest",
            "base_instrument",
            "leveraged_prices",
            "leveraged_manifest",
            "leveraged_instrument",
            "start",
            "end",
        )
        missing = [
            f"--{name.replace('_', '-')}"
            for name in required_gsa
            if getattr(args, name) is None
        ]
        if missing:
            cli.error(f"gradual-sma requires: {', '.join(missing)}")
        from .gradual_sma_runner import run_from_cli_args

        try:
            summary = run_from_cli_args(args, command=sys.argv)
        except (KeyError, TypeError, ValueError, OSError, OverflowError) as error:
            cli.error(str(error))
        print(json.dumps(summary, indent=2, allow_nan=False))
        return
    if args.method == "confidence-pilot":
        for req_name in ("prices", "manifest", "instrument"):
            if getattr(args, req_name) is None:
                cli.error(f"--{req_name} is required for confidence-pilot")
        from .confidence_pilot import run_confidence_pilot_study

        try:
            summary = run_confidence_pilot_study(
                prices_path=args.prices,
                manifest_path=args.manifest,
                member=args.member,
                instrument=args.instrument,
                price_column=args.price_column,
                research_start=str(args.research_start or "2015-01-01"),
                research_end=str(args.research_end or "2019-12-31"),
                oos_start=str(args.start or "2020-01-01"),
                end=str(args.end or "2026-12-07"),
                seed=int(args.seed if args.seed is not None else 42),
                random_control_draws=int(args.random_control_draws),
                random_control_seed=int(args.random_control_seed),
                bootstrap_resamples=int(args.bootstrap_resamples),
                bootstrap_seed=int(args.bootstrap_seed),
                primary_block_length=int(args.primary_block_length),
                output_dir=args.output,
            )
        except (KeyError, TypeError, ValueError, OSError, OverflowError) as error:
            cli.error(str(error))
        print(json.dumps(summary, indent=2, allow_nan=False))
        return
    if args.method == "shmm-study":
        for req_name in ("prices", "manifest", "member", "instrument"):
            if getattr(args, req_name) is None:
                cli.error(f"--{req_name} is required for shmm-study")
        from .shmm_study import run_shmm_study

        try:
            settings = ShmmSettings(
                training_window=args.training_window,
                test_window=args.test_window,
                hidden_states=args.hidden_states,
                observation_length=args.observation_length,
                ambiguity_hidden_states=args.ambiguity_hidden_states,
                ambiguity_sequence_length=args.ambiguity_sequence_length,
                restarts=args.restarts,
                max_iter=args.max_iter,
                rr_visit_bound=args.rr_visit_bound,
                rr_max_refinements=args.rr_max_refinements,
                rr_approximation_depth=args.rr_approximation_depth,
                seed=int(args.seed if args.seed is not None else 2011),
            )
            summary = run_shmm_study(
                prices_path=args.prices,
                manifest_path=args.manifest,
                member=args.member,
                instrument=args.instrument,
                study_mode=args.study_mode,
                price_column=args.price_column,
                sample_start=str(args.sample_start or "2007-01-24"),
                research_start=str(args.research_start or "2015-01-01"),
                research_end=str(args.research_end or "2019-12-31"),
                oos_start=str(args.start or "2020-01-01"),
                end=str(args.end or "2026-12-07"),
                settings=settings,
                bootstrap_resamples=int(args.bootstrap_resamples),
                bootstrap_seed=int(args.bootstrap_seed),
                primary_block_length=int(args.primary_block_length),
                workers=int(args.workers),
                checkpoint_dir=args.checkpoint_dir,
                output_dir=args.output,
            )
        except (KeyError, TypeError, ValueError, OSError, OverflowError) as error:
            cli.error(str(error))
        print(json.dumps(summary, indent=2, allow_nan=False))
        return
    if args.method == "vard-study":
        for req_name in (
            "prices",
            "manifest",
            "instrument",
            "start_month",
            "end_month",
        ):
            if getattr(args, req_name) is None:
                cli.error(f"--{req_name.replace('_', '-')} is required for vard-study")
        from .vard_study import run_vard_study

        try:
            analysis = json.loads(args.analysis_json) if args.analysis_json else None
            vard_settings = VardSettings(
                iterations=args.iterations,
                ensembles=args.ensembles,
                depth=args.depth,
                learning_rate=args.learning_rate,
                seed=int(args.seed if args.seed is not None else 42),
                threads=args.threads,
                rank_window=args.rank_window,
                threshold=args.threshold,
                min_train_rows=args.min_train_rows,
            )
            summary = run_vard_study(
                prices_path=args.prices,
                manifest_path=args.manifest,
                output_dir=args.output,
                instrument=args.instrument,
                start=args.start_month,
                end=args.end_month,
                execution_id=args.execution_id or args.output.name,
                settings=vard_settings,
                member=args.member,
                resume=bool(args.resume),
                max_fits=args.max_fits,
                analysis=analysis,
                workers=int(args.workers),
            )
        except (
            KeyError,
            TypeError,
            ValueError,
            OSError,
            json.JSONDecodeError,
        ) as error:
            cli.error(str(error))
        print(json.dumps(summary, indent=2, allow_nan=False))
        return
    if args.method == "two-stage-study":
        for req_name in ("prices", "manifest", "instrument"):
            if getattr(args, req_name) is None:
                cli.error(f"--{req_name} is required for two-stage-study")
        if args.member is None:
            cli.error("two-stage-study requires the registered --member path")
        import pandas as pd

        from .two_stage_study import run_two_stage_study

        try:
            analysis = json.loads(args.analysis_json) if args.analysis_json else {}
            _close, provenance = load_prices(
                args.prices, args.manifest, "Close", args.member
            )
            ohlc = pd.read_csv(args.prices)
            date_col = "Date" if "Date" in ohlc.columns else ohlc.columns[0]
            ohlc[date_col] = pd.to_datetime(ohlc[date_col])
            ohlc = ohlc.set_index(date_col).sort_index()
            voo_ohlc = None
            if analysis.get("voo_prices") and analysis.get("voo_manifest"):
                voo_ohlc = pd.read_csv(analysis["voo_prices"])
                vdc = "Date" if "Date" in voo_ohlc.columns else voo_ohlc.columns[0]
                voo_ohlc[vdc] = pd.to_datetime(voo_ohlc[vdc])
                voo_ohlc = voo_ohlc.set_index(vdc).sort_index()
            seeds = tuple(int(s) for s in analysis.get("seeds", [17]))
            m1_cache = (
                Path(analysis["m1_cache_path"])
                if analysis.get("m1_cache_path")
                else None
            )
            summary = run_two_stage_study(
                ohlc,
                provenance,
                args.instrument,
                protocol=str(analysis.get("protocol", "E3")),
                output_dir=args.output,
                execution_id=args.execution_id or args.output.name,
                voo_ohlc=voo_ohlc,
                seeds=seeds,
                m2_learning_rate=float(analysis.get("m2_learning_rate", 0.0003)),
                m2_weight_decay=float(analysis.get("m2_weight_decay", 0.01)),
                m2_epochs=int(analysis.get("m2_epochs", 60)),
                m2_patience=int(analysis.get("m2_patience", 8)),
                bootstrap_resamples=int(analysis.get("bootstrap_resamples", 5000)),
                random_control_draws=int(analysis.get("random_control_draws", 1000)),
                inference_batch_size=int(analysis.get("inference_batch_size", 64)),
                device=args.device,
                m1_cache_path=m1_cache,
            )
        except (
            KeyError,
            TypeError,
            ValueError,
            OSError,
            json.JSONDecodeError,
        ) as error:
            cli.error(str(error))
        print(json.dumps(summary, indent=2, allow_nan=False))
        return
    for req_name in ("prices", "manifest", "instrument"):
        if getattr(args, req_name) is None:
            cli.error(f"--{req_name} is required for {args.method}")
    if not args.instrument.strip():
        cli.error("Require a nonempty instrument")
    if args.method == "two-stage":
        if args.member is None:
            cli.error("Two-Stage requires the registered --member path")
        if args.output.exists():
            cli.error("Output directory already exists")
        try:
            import yaml

            config_bytes = args.config.read_bytes()
            config = yaml.safe_load(config_bytes)
            if not isinstance(config, dict):
                raise TypeError("Two-Stage config must contain a YAML mapping")
            prices, provenance = load_prices(
                args.prices, args.manifest, args.price_column, args.member
            )
            from .two_stage_runner import run_two_stage

            run = run_two_stage(
                prices,
                provenance,
                args.instrument,
                config,
                args.output,
                config_sha256=hashlib.sha256(config_bytes).hexdigest(),
                device=args.device,
                command=sys.argv,
            )
        except (
            KeyError,
            TypeError,
            ValueError,
            RuntimeError,
            FileNotFoundError,
            OSError,
        ) as error:
            cli.error(str(error))
        print(
            json.dumps(
                {
                    "status": run["status"],
                    "instrument": run["instrument"],
                    "snapshot": run["snapshot"]["snapshot"],
                    "point_in_time": run["point_in_time"],
                    "variants": list(run["variants"]),
                    "output": str(args.output),
                },
                indent=2,
            )
        )
        return
    if args.start is None or args.end is None or args.start > args.end:
        cli.error("Require start <= end")
    if args.method == "confidence" and not 0 <= args.quantile <= 1:
        cli.error("Quantile must be between zero and one")
    if args.method == "vard" and (
        not 1 <= args.ensembles <= args.iterations // 2 or args.threads < 1
    ):
        cli.error(
            "VARD requires at least two iterations per ensemble and at least one thread"
        )
    if args.batch_folds is not None and (args.method != "shmm" or args.batch_folds < 1):
        cli.error("--batch-folds requires sHMM and a positive fold count")
    if args.resume and (args.method != "shmm" or args.batch_folds is None):
        cli.error("--resume requires --batch-folds on the sHMM method")
    batch_mode = args.method == "shmm" and args.batch_folds is not None
    if args.max_batches is not None and (not batch_mode or args.max_batches < 1):
        cli.error("--max-batches requires --batch-folds and a positive count")
    if args.output.exists() and not (batch_mode and args.resume):
        cli.error("Output directory already exists")
    if batch_mode and args.resume:
        if (
            not args.output.is_dir()
            or not (args.output / "checkpoints" / "batch-state.json").is_file()
        ):
            cli.error("--resume requires an existing incomplete batched output")
        if any(
            (args.output / name).exists()
            for name in ("predictions.csv", "evaluation.json", "run.json")
        ):
            cli.error("Batched sHMM output is already finalized")
    if args.method == "always-up":
        from .baseline import run_baseline

        try:
            run_baseline(args, command=sys.argv)
        except (KeyError, TypeError, ValueError, OSError, OverflowError) as error:
            cli.error(str(error))
        return
    close, provenance = load_prices(
        args.prices, args.manifest, args.price_column, args.member
    )
    start, end = args.start.isoformat(), args.end.isoformat()
    if args.method == "confidence":
        settings = {
            "seed": args.seed if args.seed is not None else 42,
            "quantile": args.quantile,
            "window": 756,
            "update_sessions": 126,
        }
        rows = confidence(
            close,
            args.instrument,
            start,
            end,
            seed=settings["seed"],
            quantile=args.quantile,
        )
    elif args.method == "vard":
        vard_settings = VardSettings(
            seed=args.seed if args.seed is not None else 42,
            iterations=args.iterations,
            ensembles=args.ensembles,
            threads=args.threads,
        )
        settings = asdict(vard_settings)
        rows = vard(close, args.instrument, start, end, vard_settings)
    else:
        shmm_settings = ShmmSettings(
            training_window=args.training_window,
            test_window=args.test_window,
            hidden_states=args.hidden_states,
            observation_length=args.observation_length,
            ambiguity_hidden_states=args.ambiguity_hidden_states,
            ambiguity_sequence_length=args.ambiguity_sequence_length,
            restarts=args.restarts,
            max_iter=args.max_iter,
            rejection_bound=args.rejection_bound,
            rr_visit_bound=args.rr_visit_bound,
            rr_max_refinements=args.rr_max_refinements,
            rr_approximation_depth=args.rr_approximation_depth,
            seed=args.seed if args.seed is not None else 2011,
            methods=tuple(args.methods),
        )
        settings = asdict(shmm_settings)
        if batch_mode:
            if not args.resume:
                args.output.mkdir(parents=True, exist_ok=False)
            rows = run_shmm_batched(
                close,
                args.instrument,
                start,
                end,
                shmm_settings,
                args.output / "checkpoints",
                batch_folds=args.batch_folds,
                input_sha256=provenance["input_digest"],
                resume=args.resume,
                max_batches=args.max_batches,
                on_batch_complete=lambda index, next_fold: print(
                    f"Committed sHMM batch {index + 1}; next fold {next_fold}",
                    file=sys.stderr,
                ),
            )
            batch_state = json.loads(
                (args.output / "checkpoints" / "batch-state.json").read_text()
            )
            if batch_state["status"] != "complete":
                print(
                    json.dumps(
                        {
                            "status": "in_progress",
                            "completed_folds": batch_state["next_fold"],
                            "total_folds": batch_state["total_folds"],
                            "checkpoint_directory": str(args.output / "checkpoints"),
                            "resume_command": "rerun with --resume and the same input, settings, and --batch-folds",
                        },
                        indent=2,
                    )
                )
                return
        else:
            rows = shmm(close, args.instrument, start, end, shmm_settings)
    realized = rows.dropna(subset=["actual"])
    if args.method == "confidence":
        positive = realized["prediction"].eq(1)
        correct = positive.eq(realized["actual"].gt(0))
        evaluation = metrics(correct, realized["accepted"], positive)
        evaluation["ex_post_risk_coverage"] = risk_coverage(
            correct, realized["confidence"]
        )
    elif args.method == "vard":
        positive = realized["prediction"].lt(0)
        correct = positive.eq(realized["actual"].lt(0))
        evaluation = {}
        for variant in "ABCD":
            accepted = realized[f"accepted_{variant}"]
            evaluation[variant] = metrics(correct, accepted, accepted)
            evaluation[variant]["candidate_retention"] = (
                float(accepted.sum() / positive.sum()) if positive.any() else None
            )
    else:
        evaluation = evaluate_shmm(rows)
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
    if args.method == "shmm":
        metadata["method_status"] = {}
        for method, group in rows.groupby("method", sort=False):
            reasons = sorted(
                {
                    str(reason)
                    for reason in group["abstention_reason"].dropna()
                    if str(reason)
                }
            )
            metadata["method_status"][method] = {
                "status": (
                    "abstained"
                    if group["prediction"].isna().all()
                    else "partial_abstention"
                    if reasons
                    else "complete"
                ),
                "abstention_reasons": reasons,
            }
        if batch_mode:
            metadata["batching"] = {
                "folds_per_batch": args.batch_folds,
                "total_folds": batch_state["total_folds"],
                "completed_batches": len(batch_state["completed_batches"]),
                "fingerprint": batch_state["fingerprint"],
            }
    if not batch_mode:
        args.output.mkdir(parents=True, exist_ok=False)
    rows.to_csv(args.output / "predictions.csv", index=False)
    (args.output / "evaluation.json").write_text(
        json.dumps(evaluation, indent=2, allow_nan=False) + "\n"
    )
    (args.output / "run.json").write_text(
        json.dumps(metadata, indent=2, allow_nan=False) + "\n"
    )
    if args.method == "vard":
        market_data = market_data_from_verified_prices(
            close, provenance, args.instrument, args.price_column
        )
        vard_metrics_from_contract(market_data, rows).to_csv(
            args.output / "strategy.csv", index=False
        )


if __name__ == "__main__":
    main()
