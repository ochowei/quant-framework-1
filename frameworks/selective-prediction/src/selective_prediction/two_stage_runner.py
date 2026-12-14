"""Two-Stage M1/M2 execution over one verified daily price series."""

from __future__ import annotations

import importlib.metadata
import json
import math
import platform
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .two_stage import (
    DEFAULT_SPLIT,
    apply_reliability_threshold,
    build_split_plan,
    build_windows,
    calibrate_direction_thresholds,
    classify_directions,
    prediction_record,
    resolve_primary_source,
    select_reliability_threshold,
    selection_metrics,
    supported_reliability_variants,
)


def _finite_or_none(value: Any) -> float | None:
    result = float(value)
    return result if math.isfinite(result) else None


def _seed(config: dict) -> int:
    return int(config.get("seed", 17))


def _session_string(date: pd.Timestamp) -> str:
    return str(pd.Timestamp(date).date())


def _score_for_indices(
    model, windows: np.ndarray, indices: np.ndarray, device: str
) -> np.ndarray:
    from .two_stage_models import score_reliability

    return score_reliability(model, windows[indices], device)


def run_two_stage(
    prices: pd.Series,
    provenance: dict,
    instrument: str,
    config: dict,
    output_dir: str | Path,
    *,
    config_sha256: str | None = None,
    device: str = "cpu",
    primary_model=None,
    command: list[str] | None = None,
) -> dict[str, Any]:
    """Forecast, train independent M2 variants, calibrate and evaluate once."""
    if not instrument.strip():
        raise ValueError("instrument must be nonempty")
    output = Path(output_dir)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(f"Output directory must be empty: {output}")
    output.mkdir(parents=True, exist_ok=True)

    data_config = config["data"]
    primary_config = config["primary"]
    reliability_config = config["reliability"]
    start_date = data_config.get("start_date")
    end_date_exclusive = data_config.get("end_date_exclusive")
    selected_prices = prices
    if start_date:
        selected_prices = selected_prices.loc[
            selected_prices.index >= pd.Timestamp(start_date)
        ]
    if end_date_exclusive:
        selected_prices = selected_prices.loc[
            selected_prices.index < pd.Timestamp(end_date_exclusive)
        ]
    windows = build_windows(
        selected_prices,
        lookback=int(data_config["lookback"]),
        horizon=int(data_config["horizon"]),
        movement_threshold=float(data_config["movement_threshold"]),
    )
    split_plan = build_split_plan(
        len(selected_prices),
        windows.decision_indices,
        windows.target_indices,
        config.get("split"),
        split_dates=config.get("split_dates"),
        observation_dates=selected_prices.index,
    )
    stage_indices = split_plan["indices"]
    m1_validation_indices = stage_indices["m1_validation"]
    if len(m1_validation_indices) < 2:
        raise ValueError(
            "M1 validation has too few mature samples to calibrate directions"
        )

    source = resolve_primary_source(primary_config)
    if primary_model is None:
        from .two_stage_models import ChronosPrimary

        primary_model = ChronosPrimary(source, device=device)
    target_stages = (
        "m1_validation",
        "m2_training",
        "m2_model_validation",
        "m2_threshold_validation",
        "final_test",
    )
    forecast_indices = np.unique(
        np.concatenate([stage_indices[name] for name in target_stages])
    )
    if len(forecast_indices) == 0:
        raise ValueError("No mature M1 validation or evaluation samples are available")
    np.random.seed(_seed(config))
    try:
        import torch

        torch.manual_seed(_seed(config))
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(_seed(config))
    except ImportError:
        pass
    p_up, p_down = primary_model.probabilities(
        windows.windows[forecast_indices],
        windows.start_prices[forecast_indices],
        horizon=int(data_config["horizon"]),
        movement_threshold=float(data_config["movement_threshold"]),
        batch_size=int(primary_config.get("inference_batch_size", 16)),
    )
    p_up_by_index = np.full(len(windows.labels), np.nan, dtype=np.float32)
    p_down_by_index = np.full(len(windows.labels), np.nan, dtype=np.float32)
    p_up_by_index[forecast_indices] = p_up
    p_down_by_index[forecast_indices] = p_down
    direction_thresholds = calibrate_direction_thresholds(
        p_up_by_index[m1_validation_indices],
        p_down_by_index[m1_validation_indices],
        windows.labels[m1_validation_indices],
    )
    primary_prediction = np.zeros(len(windows.labels), dtype=np.int8)
    primary_prediction[forecast_indices] = classify_directions(
        p_up_by_index[forecast_indices],
        p_down_by_index[forecast_indices],
        **direction_thresholds,
    )

    test_indices = stage_indices["final_test"]
    if len(test_indices) == 0:
        raise ValueError("Final test block has no mature seven-session targets")
    variant_names = reliability_config.get(
        "variants", list(supported_reliability_variants())
    )
    if len(set(variant_names)) != len(variant_names) or any(
        name not in supported_reliability_variants() for name in variant_names
    ):
        raise ValueError("reliability variants must be selected from the supported set")
    test_predictions: list[dict[str, Any]] = []
    reports: dict[str, Any] = {}
    model_dir = output / "models"
    model_dir.mkdir(exist_ok=True)
    minimum_train = int(reliability_config.get("minimum_training_samples", 20))
    minimum_model_validation = int(
        reliability_config.get("minimum_model_validation_samples", 5)
    )
    minimum_threshold_validation = int(
        reliability_config.get("minimum_threshold_validation_samples", 5)
    )
    threshold_config = {
        "risk_cap": float(reliability_config["risk_cap"]),
        "minimum_coverage": float(reliability_config["minimum_coverage"]),
    }

    for variant in variant_names:
        side_reports: dict[str, Any] = {}
        accepted = np.zeros(len(test_indices), dtype=bool)
        test_scores = np.full(len(test_indices), np.nan, dtype=np.float32)
        test_thresholds = np.full(len(test_indices), np.nan, dtype=np.float32)
        for side, side_name in ((1, "up"), (-1, "down")):
            train_candidates = stage_indices["m2_training"]
            model_val_candidates = stage_indices["m2_model_validation"]
            threshold_val_candidates = stage_indices["m2_threshold_validation"]
            side_train = train_candidates[primary_prediction[train_candidates] == side]
            side_model_val = model_val_candidates[
                primary_prediction[model_val_candidates] == side
            ]
            side_threshold_val = threshold_val_candidates[
                primary_prediction[threshold_val_candidates] == side
            ]
            side_test_local = np.flatnonzero(primary_prediction[test_indices] == side)
            side_test = test_indices[side_test_local]
            side_report: dict[str, Any] = {
                "n_train": len(side_train),
                "n_model_validation": len(side_model_val),
                "n_threshold_validation": len(side_threshold_val),
                "n_test_m1_signals": len(side_test),
                **threshold_config,
            }
            if len(side_train) < minimum_train:
                side_report["status"] = "insufficient_training_samples"
                side_reports[side_name] = side_report
                continue
            if len(side_model_val) < minimum_model_validation:
                side_report["status"] = "insufficient_model_validation_samples"
                side_reports[side_name] = side_report
                continue
            if len(side_threshold_val) < minimum_threshold_validation:
                side_report["status"] = "insufficient_threshold_validation_samples"
                side_reports[side_name] = side_report
                continue

            train_correct = primary_prediction[side_train] == windows.labels[side_train]
            model_val_correct = (
                primary_prediction[side_model_val] == windows.labels[side_model_val]
            )
            seed = _seed(config)
            from .two_stage_models import fit_reliability_model

            model, best_epoch = fit_reliability_model(
                windows.windows[side_train],
                train_correct.astype(np.float32),
                windows.windows[side_model_val],
                model_val_correct.astype(np.float32),
                variant=variant,
                lookback=int(data_config["lookback"]),
                model_config=reliability_config,
                seed=seed,
                device=device,
            )
            side_report["best_epoch"] = best_epoch
            calibration_scores = _score_for_indices(
                model, windows.windows, side_threshold_val, device
            )
            calibration_correct = (
                primary_prediction[side_threshold_val]
                == windows.labels[side_threshold_val]
            )
            operating_point = select_reliability_threshold(
                calibration_scores,
                calibration_correct,
                **threshold_config,
            )
            side_report.update(operating_point)
            if operating_point["feasible"]:
                side_report["status"] = "feasible"
                if len(side_test):
                    scores = _score_for_indices(
                        model, windows.windows, side_test, device
                    )
                    execute = apply_reliability_threshold(scores, operating_point)
                    test_scores[side_test_local] = scores
                    test_thresholds[side_test_local] = float(
                        operating_point["threshold"]
                    )
                    accepted[side_test_local] = execute
            else:
                side_report["status"] = "no_feasible_validation_threshold"
            torch_state = {
                "state_dict": model.cpu().state_dict(),
                "variant": variant,
                "side": side_name,
                "instrument": instrument,
                "threshold": operating_point["threshold"],
                "threshold_feasible": operating_point["feasible"],
                "seed": seed,
                "lookback": int(data_config["lookback"]),
            }
            import torch

            torch.save(
                torch_state, model_dir / f"{instrument}_{side_name}_{variant}.pt"
            )
            side_reports[side_name] = side_report

        test_metrics = selection_metrics(
            primary_prediction[test_indices],
            windows.labels[test_indices],
            accepted,
            test_scores,
        )
        reports[variant] = {"sides": side_reports, "test": test_metrics}
        for offset, sample_index in enumerate(test_indices):
            direction = int(primary_prediction[sample_index])
            score = _finite_or_none(test_scores[offset])
            threshold = _finite_or_none(test_thresholds[offset])
            side_name = "up" if direction == 1 else "down" if direction == -1 else None
            side_status = (
                side_reports.get(side_name, {}).get("status") if side_name else None
            )
            if direction == 0:
                reason = "m1_no_directional_signal"
            elif side_status == "no_feasible_validation_threshold":
                reason = "no_feasible_validation_threshold"
            elif side_status != "feasible":
                reason = side_status or "m2_model_unavailable"
            elif not accepted[offset]:
                reason = "below_reliability_threshold"
            else:
                reason = None
            row = prediction_record(
                instrument=instrument,
                observation_window_start_date=_session_string(
                    windows.observation_window_start_dates[sample_index]
                ),
                observation_window_end_date=_session_string(
                    windows.observation_window_end_dates[sample_index]
                ),
                decision_date=_session_string(windows.decision_dates[sample_index]),
                target_start_date=_session_string(
                    windows.target_start_dates[sample_index]
                ),
                target_end_date=_session_string(windows.target_end_dates[sample_index]),
                variant=variant,
                p_up=float(p_up_by_index[sample_index]),
                p_down=float(p_down_by_index[sample_index]),
                primary_direction=direction,
                reliability_score=score,
                reliability_threshold=threshold,
                accepted=bool(accepted[offset]),
                abstention_reason=reason,
            )
            row["truth"] = int(windows.labels[sample_index])
            row["realized_return"] = float(windows.returns[sample_index])
            test_predictions.append(row)

    boundary_dates = {
        name: (
            _session_string(selected_prices.index[position])
            if position < len(selected_prices)
            else None
        )
        for name, position in split_plan["boundaries"].items()
    }
    model_record = {key: value for key, value in source.items() if key != "load_target"}
    limitations = ["Snapshot point-in-time availability is not established."]
    if source["kind"] == "public_pretrained":
        limitations.extend(
            [
                "This run uses a public pretrained Chronos checkpoint, not the paper's fine-tuned T5-Large weights.",
                "The paper's author-provided training data and fine-tuned T5-Large weights were not supplied by this run.",
            ]
        )
    else:
        limitations.append(
            "Loading an approved fine-tuned checkpoint does not by itself establish that it is the paper's archived checkpoint."
        )
    limitations.append(
        "This engineering exploration does not establish exact paper reproduction or strategy performance."
    )
    run_record = {
        "status": "engineering_exploration",
        "created_at": datetime.now(UTC).isoformat(),
        "instrument": instrument,
        "snapshot": provenance,
        "point_in_time": provenance.get("point_in_time", "unverified"),
        "model": model_record,
        "runtime_versions": {
            "chronos_forecasting": _distribution_version("chronos-forecasting"),
            "torch": _distribution_version("torch"),
        },
        "seed": _seed(config),
        "device": device,
        "python": platform.python_version(),
        "config_sha256": config_sha256,
        "parameters": {
            "lookback_sessions": int(data_config["lookback"]),
            "horizon_observations": int(data_config["horizon"]),
            "movement_threshold": float(data_config["movement_threshold"]),
            "m1_validation_direction_thresholds": direction_thresholds,
            "split_fractions": {**DEFAULT_SPLIT, **config.get("split", {})},
            "m2_validation_use": {
                "early_stopping": "m2_model_validation",
                "threshold_selection": "m2_threshold_validation",
            },
            **threshold_config,
        },
        "time_contract": {
            "observation_window": (
                f"{int(data_config['lookback'])} observed sessions through and "
                "including the decision session"
            ),
            "decision": "after the observation session close; features use no later session",
            "target_interval": (
                "selected price from the decision session close to the close "
                f"{int(data_config['horizon'])} observations later"
            ),
            "label_maturity": "the target-end session close",
            "purge_rule": "a training or validation label is eligible only when target index is before the next stage's first decision index",
        },
        "split_boundaries": {
            "observation_indices": split_plan["boundaries"],
            "first_session_at_or_after_boundary": boundary_dates,
        },
        "stage_sample_counts": {
            name: len(indices) for name, indices in stage_indices.items()
        },
        "variants": reports,
        "command": command,
        "limitations": limitations,
    }
    predictions_path = output / "predictions.csv"
    pd.DataFrame(test_predictions).to_csv(predictions_path, index=False)
    (output / "report.json").write_text(
        json.dumps(reports, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    (output / "run.json").write_text(
        json.dumps(run_record, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    return run_record


def _distribution_version(distribution: str) -> str | None:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None
