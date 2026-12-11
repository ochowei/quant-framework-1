"""Integrated baseline acceptance cases using independently specified sessions."""

import csv
import hashlib
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.contracts import (
    Outcome,
    OutcomeBatch,
    Prediction,
    PredictionBatch,
    ReliabilityEstimate,
    Selection,
    SelectionStatus,
)
from selective_prediction.evaluation import SharedPredictionEvaluator

SESSIONS = ("2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07", "2025-01-08")
PRICES = (100, 105, 103, 103, 110)


def _write_inputs(root, prices=PRICES, dates=SESSIONS):
    root.mkdir()
    price_file = root / "XYZ.csv"
    price_file.write_text(
        "Date,Adj Close\n"
        + "".join(
            f"{session},{price}\n" for session, price in zip(dates, prices, strict=True)
        )
    )
    manifest = root / "snapshot.yaml"
    manifest.write_text(
        "id: synthetic-snapshot\n"
        "source_id: synthetic\n"
        "dataset_version: '1.0'\n"
        f"sha256: {hashlib.sha256(price_file.read_bytes()).hexdigest()}\n"
    )
    calendar = root / "calendar.json"
    calendar.write_text(
        json.dumps(
            {
                "id": "synthetic-exchange",
                "version": "1",
                "coverage_start": "2025-01-01",
                "coverage_end": "2025-01-09",
                "sessions": [*SESSIONS, "2025-01-09"],
            }
        )
    )
    return price_file, manifest, calendar


def _run(inputs, output, fee_bps=100):
    prices, manifest, calendar = inputs
    return subprocess.run(
        [
            str(Path(sys.executable).with_name("selective-prediction")),
            "always-up",
            "--prices",
            str(prices),
            "--manifest",
            str(manifest),
            "--instrument",
            "XYZ",
            "--dataset-id",
            "synthetic-dataset",
            "--price-column",
            "Adj Close",
            "--price-unit",
            "USD",
            "--adjustment-semantics",
            "total_return_proxy",
            "--calendar",
            str(calendar),
            "--calendar-sha256",
            hashlib.sha256(calendar.read_bytes()).hexdigest(),
            "--start",
            SESSIONS[0],
            "--end",
            SESSIONS[-1],
            "--initial-capital",
            "100000",
            "--currency",
            "USD",
            "--fee-bps",
            str(fee_bps),
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def _read_csv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def _metric_values(output, key):
    payload = json.loads((output / "evaluation.json").read_text())
    return {metric["name"]: metric["value"] for metric in payload[key]}


@scenario(
    "../features/daily-baseline.feature",
    "Evaluate an unconditional baseline using the shared entrypoint",
)
@pytest.mark.requirement("SP-038", "SP-040", "SP-041", "SP-042", "SP-043", "SP-044")
def test_integrated_baseline():
    pass


@scenario(
    "../features/daily-baseline.feature",
    "Future prices do not change earlier baseline decisions",
)
@pytest.mark.requirement("SP-039")
def test_baseline_causality():
    pass


@given(
    "verified synthetic prices with rising, falling and flat sessions",
    target_fixture="baseline_inputs",
)
def baseline_inputs(tmp_path):
    return _write_inputs(tmp_path / "source")


@when(
    "the integrated daily baseline runs through the framework CLI",
    target_fixture="baseline_output",
)
def baseline_output(tmp_path, baseline_inputs):
    output = tmp_path / "run"
    result = _run(baseline_inputs, output)
    assert result.returncode == 0, result.stderr
    return output


@then("all predictions are accepted and mature prediction metrics match the labels")
def verify_predictions(baseline_output):
    rows = _read_csv(baseline_output / "predictions.csv")
    assert len(rows) == 5
    assert all(row["method_id"] == "always_up" for row in rows)
    assert all(float(row["prediction_value"]) == 1 for row in rows)
    assert all(float(row["reliability_value"]) == 1 for row in rows)
    assert all(row["selection_status"] == "accepted" for row in rows)
    assert not {"actual", "realized_return", "realized_direction"} & rows[0].keys()
    outcomes = _read_csv(baseline_output / "outcomes.csv")
    mature = [row for row in outcomes if row["label_matured_at"]]
    assert [int(row["realized_direction"]) for row in mature] == [1, -1, 0, 1]
    values = _metric_values(baseline_output, "prediction_metrics")
    assert values["accuracy"] == pytest.approx(0.5)
    assert values["coverage"] == pytest.approx(1.0)
    assert values["selective_risk"] == pytest.approx(0.5)
    assert values["ineligible_outcomes"] == 1


@then(
    "the investment equity includes one initial purchase and fee without a terminal sale"
)
def verify_equity(baseline_output):
    rows = _read_csv(baseline_output / "equity.csv")
    assert len(rows) == 5
    assert [float(row["total_value"]) for row in rows] == pytest.approx(
        [99000, 103950, 101970, 101970, 108900]
    )
    assert rows[0]["daily_return"] == ""
    assert [float(row["exposure"]) for row in rows] == [1] * 5
    assert [float(row["turnover"]) for row in rows] == [1, 0, 0, 0, 0]
    assert [float(row["fee_amount"]) for row in rows] == [1000, 0, 0, 0, 0]
    values = _metric_values(baseline_output, "strategy_metrics")
    assert values["total_return"] == pytest.approx(0.089)
    assert values["mdd"] == pytest.approx(103 / 105 - 1)
    assert values["trade_count"] == 1


@when(
    "the integrated baseline is rerun with only a later price changed",
    target_fixture="baseline_comparison",
)
def baseline_comparison(tmp_path, baseline_inputs):
    first, second = tmp_path / "first", tmp_path / "second"
    altered = _write_inputs(tmp_path / "altered", (*PRICES[:-1], 80))
    for inputs, output in ((baseline_inputs, first), (altered, second)):
        result = _run(inputs, output)
        assert result.returncode == 0, result.stderr
    return first, second


@then("earlier prediction and selection records are identical")
def verify_causality(baseline_comparison):
    first, second = baseline_comparison
    before = _read_csv(first / "predictions.csv")
    after = _read_csv(second / "predictions.csv")
    assert before[:-1] == after[:-1]


@pytest.mark.requirement("SP-039", "SP-044")
def test_missing_scheduled_session_rejected(tmp_path):
    inputs = _write_inputs(
        tmp_path / "missing", (100, 105, 103, 110), SESSIONS[:3] + SESSIONS[4:]
    )
    output = tmp_path / "invalid"
    result = _run(inputs, output)
    assert result.returncode != 0
    assert "missing" in result.stderr.lower() and "session" in result.stderr.lower()
    assert not output.exists()


@pytest.mark.requirement("SP-041")
@pytest.mark.parametrize("fee_bps", [-1, 10000])
def test_invalid_initial_fee_rejected(tmp_path, fee_bps):
    baseline_inputs = _write_inputs(tmp_path / "source")
    output = tmp_path / "invalid"
    result = _run(baseline_inputs, output, fee_bps)
    assert result.returncode != 0
    assert "fee" in result.stderr.lower()
    assert not output.exists()


@pytest.mark.requirement("SP-043")
def test_shared_evaluator_handles_always_up_and_flat_labels():
    start, end = date(2025, 1, 2), date(2025, 1, 3)
    prediction = Prediction(
        prediction_id="p1",
        instrument="XYZ",
        method_id="always_up",
        variant_id="baseline",
        decision_time=start,
        information_cutoff=start,
        training_cutoff=None,
        target_start=start,
        target_end=end,
        prediction_type="binary_direction",
        prediction_value=1,
        reliability=ReliabilityEstimate(
            "fixed_confidence_score", 1.0, "fixed_acceptance_score"
        ),
        diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
    )
    batch = PredictionBatch(
        (prediction,),
        (Selection("p1", SelectionStatus.ACCEPTED, "always_accept"),),
    )
    evaluator = SharedPredictionEvaluator()
    empty = evaluator.evaluate(batch, OutcomeBatch(()))
    assert {m.name: m.value for m in empty.items}["accuracy"] is None
    flat = Outcome("p1", start, end, 0.0, 0, 0, end, None)
    metrics = {
        m.name: m.value for m in evaluator.evaluate(batch, OutcomeBatch((flat,))).items
    }
    assert metrics["accuracy"] == 0
    assert metrics["coverage"] == 1
    assert metrics["selective_risk"] == 1


def _market_data(values=PRICES):
    from selective_prediction.contracts import MarketData, MarketObservation

    return MarketData(
        instrument="XYZ",
        observations=tuple(
            MarketObservation(session_date=date.fromisoformat(session), price=price)
            for session, price in zip(SESSIONS[: len(values)], values, strict=True)
        ),
        source_id="synthetic",
        dataset_id="synthetic-dataset",
        snapshot_id="synthetic-snapshot",
        member=None,
        input_sha256="a" * 64,
        price_field="Adj Close",
        frequency="daily",
        price_unit="USD",
        adjustment_semantics="total_return_proxy",
    )


def _always_up(data):
    from selective_prediction.baseline import AlwaysUpMethod
    from selective_prediction.interfaces import PredictionRequest

    return AlwaysUpMethod().run(
        PredictionRequest(
            data,
            data.instrument,
            {
                "start": data.observations[0].session_date,
                "end": data.observations[-1].session_date,
                "calendar": {
                    "id": "synthetic-exchange",
                    "version": "1",
                    "coverage_start": SESSIONS[0],
                    "coverage_end": "2025-01-09",
                    "sessions": [*SESSIONS, "2025-01-09"],
                },
            },
        )
    )


@pytest.mark.requirement("SP-038", "SP-039")
def test_common_method_contract_uses_fixed_score_and_independent_calendar():
    data = _market_data()
    batch = _always_up(data)
    assert batch == _always_up(_market_data((*PRICES[:-1], 80)))
    assert len(batch.predictions) == len(data.observations)
    assert batch.predictions[-1].target_end == date(2025, 1, 9)
    assert all(item.training_cutoff is None for item in batch.predictions)
    assert all(
        item.reliability
        == ReliabilityEstimate("fixed_confidence_score", 1, "fixed_acceptance_score")
        for item in batch.predictions
    )
    assert all(item.status is SelectionStatus.ACCEPTED for item in batch.selections)


@pytest.mark.requirement("SP-040")
def test_strategy_consumes_signals_and_preserves_no_signal_contract():
    from dataclasses import replace

    from selective_prediction.contracts import ContractValidationError
    from selective_prediction.daily_strategy import BuyAndHoldStrategy

    data = _market_data()
    batch = _always_up(data)
    strategy = BuyAndHoldStrategy(fee_bps=100)
    results = strategy.run(data, batch)
    assert results == strategy.run(data)
    assert all(row.realized_return is None for row in results.results)
    assert all(row.actual_execution_price is None for row in results.results)
    assert [row.turnover for row in results.results] == [1, 0, 0, 0, 0]
    rejected = replace(batch.selections[0], status=SelectionStatus.REJECTED)
    with pytest.raises(ContractValidationError, match="signal"):
        strategy.run(
            data,
            PredictionBatch(batch.predictions, (rejected, *batch.selections[1:])),
        )
    with pytest.raises(ContractValidationError, match="signal"):
        strategy.run(
            data, PredictionBatch(batch.predictions[:-1], batch.selections[:-1])
        )


@pytest.mark.requirement("SP-041", "SP-042")
def test_daily_metrics_insufficient_constant_and_missing_outcomes():
    from selective_prediction.contracts import (
        ContractValidationError,
        StrategyOutcomeBatch,
    )
    from selective_prediction.daily_strategy import (
        BuyAndHoldStrategy,
        DailyStrategyEvaluator,
        daily_strategy_outcomes,
    )

    evaluator = DailyStrategyEvaluator(initial_capital=100)
    for values, expected_vol in (((100, 100), None), ((100, 100, 100), 0)):
        data = _market_data(values)
        results = BuyAndHoldStrategy().run(data, _always_up(data))
        outcomes = daily_strategy_outcomes(results, data)
        metrics = {m.name: m.value for m in evaluator.evaluate(results, outcomes).items}
        assert metrics["annualized_volatility"] == expected_vol
        assert metrics["mdd"] == 0
        assert metrics["cagr"] == 0
        assert metrics["sharpe"] is None
        assert metrics["calmar"] is None
        with pytest.raises(ContractValidationError, match="outcomes"):
            evaluator.evaluate(results, StrategyOutcomeBatch(()))

    data = _market_data((100, 100, 100))
    results = BuyAndHoldStrategy(fee_bps=100).run(data, _always_up(data))
    outcomes = daily_strategy_outcomes(results, data)
    metrics = {m.name: m.value for m in evaluator.evaluate(results, outcomes).items}
    assert metrics["mdd"] == pytest.approx(-0.01)
    assert metrics["total_return"] == pytest.approx(-0.01)
    assert metrics["total_transaction_cost"] == 1
    assert metrics["annualized_volatility"] == 0
    assert metrics["sharpe"] is None
