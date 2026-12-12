"""Deterministic prediction baseline using the common decision contracts."""

from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import json
import math
import platform
from dataclasses import asdict
from datetime import date
from itertools import pairwise

import yaml

from .contracts import (
    ContractValidationError,
    MarketData,
    MarketObservation,
    Outcome,
    OutcomeBatch,
    Prediction,
    PredictionBatch,
    ReliabilityEstimate,
    Selection,
    SelectionStatus,
)
from .daily_strategy import (
    BuyAndHoldStrategy,
    DailyStrategyEvaluator,
    daily_strategy_outcomes,
)
from .data import load_prices
from .evaluation import SharedPredictionEvaluator
from .interfaces import PredictionRequest, SelectivePredictionMethod


def _sessions(calendar):
    sessions = tuple(date.fromisoformat(value) for value in calendar["sessions"])
    if not sessions or list(sessions) != sorted(set(sessions)):
        raise ContractValidationError("calendar sessions must be unique and ordered")
    start = date.fromisoformat(calendar["coverage_start"])
    end = date.fromisoformat(calendar["coverage_end"])
    if not start <= sessions[0] <= sessions[-1] <= end:
        raise ContractValidationError("calendar sessions outside coverage")
    if not all(
        isinstance(calendar.get(key), str) and calendar[key].strip()
        for key in ("id", "version")
    ):
        raise ContractValidationError("calendar ID and version are required")
    return sessions, start, end


class AlwaysUpMethod(SelectivePredictionMethod):
    """No fitted state or features; all scheduled decisions are accepted."""

    def run(self, request: PredictionRequest) -> PredictionBatch:
        data = request.market_data
        if request.instrument != data.instrument or data.frequency != "daily":
            raise ContractValidationError("invalid baseline request")
        calendar = request.settings["calendar"]
        sessions, coverage_start, coverage_end = _sessions(calendar)
        start, end = request.settings["start"], request.settings["end"]
        if not coverage_start <= start <= end <= coverage_end:
            raise ContractValidationError("requested dates outside calendar coverage")
        expected = tuple(day for day in sessions if start <= day <= end)
        dates = tuple(item.session_date for item in data.observations)
        if len(expected) < 2:
            raise ContractValidationError("at least two scheduled sessions required")
        if dates != expected:
            raise ContractValidationError("missing or unexpected trading session")
        if request.decision_times and request.decision_times != expected:
            raise ContractValidationError("decision times differ from calendar")
        avail_by_session = {
            obs.session_date: obs.available_at for obs in data.observations
        }
        following = dict(pairwise(sessions))
        predictions = tuple(
            Prediction(
                prediction_id=f"always_up:{data.instrument}:{session}",
                instrument=data.instrument,
                method_id="always_up",
                variant_id="baseline",
                decision_time=session,
                information_cutoff=session,
                training_cutoff=None,
                target_start=session,
                target_end=following.get(session),
                prediction_type="binary_direction",
                prediction_value=1,
                reliability=ReliabilityEstimate(
                    "fixed_confidence_score", 1.0, "fixed_acceptance_score"
                ),
                diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
                signal_available_at=avail_by_session.get(session),
            )
            for session in expected
        )
        selections = tuple(
            Selection(item.prediction_id, SelectionStatus.ACCEPTED, "always_accept")
            for item in predictions
        )
        return PredictionBatch(predictions, selections)


def prediction_outcomes(predictions: PredictionBatch, data: MarketData) -> OutcomeBatch:
    prices = {item.session_date: item.price for item in data.observations}
    outcomes = []
    for item in predictions.predictions:
        if item.target_end not in prices:
            outcomes.append(
                Outcome(
                    item.prediction_id,
                    item.target_start,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                )
            )
            continue
        realized = prices[item.target_end] / prices[item.target_start] - 1
        direction = int(realized > 0) - int(realized < 0)
        outcomes.append(
            Outcome(
                prediction_id=item.prediction_id,
                target_observed_start=item.target_start,
                target_observed_end=item.target_end,
                realized_return=realized,
                realized_direction=direction,
                realized_label=int(direction > 0),
                label_matured_at=item.target_end,
                outcome_available_at=None,
            )
        )
    return OutcomeBatch(tuple(outcomes))


def _write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _write_json(path, payload):
    path.write_text(
        json.dumps(payload, indent=2, allow_nan=False, default=str) + "\n",
        encoding="utf-8",
    )


def run_baseline(args, *, command):
    """Compose the existing method, evaluator, strategy and evaluator interfaces."""
    if not args.calendar or not args.calendar_sha256 or not args.dataset_id:
        raise ContractValidationError(
            "calendar, calendar SHA-256 and dataset ID required"
        )
    if (
        args.adjustment_semantics != "total_return_proxy"
        or not args.price_unit
        or args.price_unit != args.currency
    ):
        raise ContractValidationError(
            "declare compatible price adjustment and currency"
        )
    raw_calendar = args.calendar.read_bytes()
    calendar_digest = hashlib.sha256(raw_calendar).hexdigest()
    if calendar_digest != args.calendar_sha256:
        raise ContractValidationError("calendar SHA-256 mismatch")
    calendar = json.loads(raw_calendar)
    sessions, coverage_start, coverage_end = _sessions(calendar)
    if not coverage_start <= args.start <= args.end <= coverage_end:
        raise ContractValidationError("requested dates outside calendar coverage")
    close, provenance = load_prices(
        args.prices, args.manifest, args.price_column, args.member
    )
    manifest = yaml.safe_load(args.manifest.read_text())
    if manifest.get("dataset_id") not in (None, args.dataset_id):
        raise ContractValidationError("dataset identity mismatch")
    expected = [day for day in sessions if args.start <= day <= args.end]
    if (
        not expected
        or expected[0] < close.index[0].date()
        or expected[-1] > close.index[-1].date()
    ):
        raise ContractValidationError("price coverage missing expected session")
    data = MarketData(
        instrument=args.instrument,
        observations=tuple(
            MarketObservation(session_date=day.date(), price=float(price))
            for day, price in close.items()
            if args.start <= day.date() <= args.end
        ),
        source_id=provenance["source"] or provenance["snapshot"],
        dataset_id=args.dataset_id,
        snapshot_id=provenance["snapshot"],
        member=provenance["member"],
        input_sha256=provenance["input_digest"],
        price_field=args.price_column,
        frequency="daily",
        price_unit=args.price_unit,
        adjustment_semantics=args.adjustment_semantics,
    )
    request = PredictionRequest(
        data,
        data.instrument,
        {"start": args.start, "end": args.end, "calendar": calendar},
    )
    predictions = AlwaysUpMethod().run(request)
    strategy = BuyAndHoldStrategy(fee_bps=args.fee_bps, currency=args.currency)
    decisions = strategy.run(data, predictions)
    outcomes = prediction_outcomes(predictions, data)
    strategy_outcomes = daily_strategy_outcomes(decisions, data)
    prediction_metrics = SharedPredictionEvaluator().evaluate(predictions, outcomes)
    evaluator = DailyStrategyEvaluator(
        initial_capital=args.initial_capital, risk_free_rate=args.risk_free_rate
    )
    strategy_metrics = evaluator.evaluate(decisions, strategy_outcomes)
    equity = evaluator.equity(decisions, strategy_outcomes)
    first_price = data.observations[0].price
    for row, observation in zip(equity, data.observations, strict=True):
        row["proxy_price"] = observation.price
        expected_value = (
            args.initial_capital * (1 - strategy.fee) * observation.price / first_price
        )
        if not math.isclose(row["total_value"], expected_value, rel_tol=1e-10):
            raise ContractValidationError("daily valuation does not reconcile")
    selections = {item.prediction_id: item for item in predictions.selections}
    prediction_rows = []
    for item in predictions.predictions:
        selection = selections[item.prediction_id]
        prediction_rows.append(
            {
                "prediction_id": item.prediction_id,
                "instrument": item.instrument,
                "method_id": item.method_id,
                "variant_id": item.variant_id,
                "decision_time": item.decision_time,
                "information_cutoff": item.information_cutoff,
                "training_cutoff": item.training_cutoff,
                "target_start": item.target_start,
                "target_end": item.target_end,
                "prediction_type": item.prediction_type,
                "prediction_value": item.prediction_value,
                "reliability_name": item.reliability.name,
                "reliability_value": item.reliability.value,
                "reliability_unit": item.reliability.unit,
                "selection_status": selection.status.value,
                "selection_reason": selection.reason,
            }
        )
    evaluation = {
        "prediction_metrics": [asdict(item) for item in prediction_metrics.items],
        "strategy_metrics": [asdict(item) for item in strategy_metrics.items],
    }
    run = {
        "mode": "exploration",
        "method": "always_up",
        "strategy": "buy_and_hold_daily",
        "instrument": args.instrument,
        "dataset_id": args.dataset_id,
        "requested_period": [args.start, args.end],
        "actual_period": [expected[0], expected[-1]],
        "input": provenance,
        "calendar": {
            "id": calendar["id"],
            "version": calendar["version"],
            "sha256": calendar_digest,
            "coverage_start": coverage_start,
            "coverage_end": coverage_end,
        },
        "settings": {
            "initial_capital": args.initial_capital,
            "currency": args.currency,
            "fee_bps": args.fee_bps,
            "fee_basis": "initial_capital_fraction",
            "risk_free_rate": args.risk_free_rate,
            "price_unit": args.price_unit,
            "adjustment_semantics": args.adjustment_semantics,
            "cash_yield": 0,
            "slippage": "not_modeled",
            "tax": "not_modeled",
            "execution": "precommitted_close_proxy",
            "tradability_verified": False,
            "prediction_horizon_sessions": 1,
            "flat_label": "non_up",
            "reliability": "fixed_acceptance_score_not_probability",
        },
        "environment": {
            "python": platform.python_version(),
            "framework_version": importlib.metadata.version("selective-prediction"),
        },
        "command": command,
        "point_in_time": provenance["point_in_time"],
    }
    args.output.mkdir(parents=True, exist_ok=False)
    _write_csv(args.output / "predictions.csv", prediction_rows)
    _write_csv(
        args.output / "outcomes.csv", [asdict(item) for item in outcomes.outcomes]
    )
    _write_csv(args.output / "equity.csv", equity)
    _write_json(args.output / "evaluation.json", evaluation)
    _write_json(args.output / "run.json", run)
    return run
