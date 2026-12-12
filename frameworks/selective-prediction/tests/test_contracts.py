"""Specification examples and validation for shared decision contracts."""

import hashlib
import importlib
import importlib.util
import inspect
import json
from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from pytest_bdd import given, scenario, then, when

FEATURE = "../features/shared-prediction-contracts.feature"


def _contracts():
    spec = importlib.util.find_spec("selective_prediction.contracts")
    assert spec is not None, "shared prediction contracts are not implemented"
    return importlib.import_module("selective_prediction.contracts")


def _interfaces():
    spec = importlib.util.find_spec("selective_prediction.interfaces")
    assert spec is not None, "shared method interfaces are not implemented"
    return importlib.import_module("selective_prediction.interfaces")


def _market_data(api):
    return api.MarketData(
        instrument="XYZ",
        observations=(
            api.MarketObservation(
                session_date=date(2026, 1, 2),
                price=100.0,
                available_at=None,
                tradable_at=None,
            ),
        ),
        source_id="market-source",
        dataset_id="market-data-daily",
        snapshot_id="snapshot-2026-01",
        member="stocks/XYZ.csv",
        input_sha256="a" * 64,
        price_field="Close",
        frequency="daily",
        price_unit=None,
        adjustment_semantics=None,
    )


def _prediction(api, **overrides):
    fields = {
        "prediction_id": "prediction-1",
        "instrument": "XYZ",
        "method_id": "confidence",
        "variant_id": "default",
        "decision_time": date(2026, 1, 2),
        "information_cutoff": date(2026, 1, 2),
        "training_cutoff": date(2026, 1, 1),
        "target_start": date(2026, 1, 2),
        "target_end": date(2026, 1, 5),
        "prediction_type": "binary_direction",
        "prediction_value": 1,
        "reliability": api.ReliabilityEstimate(
            name="confidence_score", value=0.8, unit="model_score"
        ),
        "diagnostics": {
            "class_labels": {"0": "non_up", "1": "up"},
            "selected_model": "random_forest",
        },
    }
    fields.update(overrides)
    return api.Prediction(**fields)


def _selection(
    api, prediction_id="prediction-1", status="accepted", reason="selected_by_rule"
):
    return api.Selection(
        prediction_id=prediction_id,
        status=status,
        reason=reason,
        diagnostics={},
    )


@scenario(
    FEATURE, "A MarketData record retains verified identity and unknown source times"
)
@pytest.mark.requirement("SP-027", "SP-033")
def test_market_data_contract():
    pass


@given(
    "a verified daily price series with an unknown source availability time",
    target_fixture="raw_market_data",
)
def verified_series():
    return {"instrument": "XYZ", "sha256": "a" * 64, "available_at": None}


@when("it is wrapped as MarketData", target_fixture="market_data")
def wrap_market_data(raw_market_data):
    api = _contracts()
    return _market_data(api)


@then("its snapshot identity and unknown time remain unchanged")
def verify_market_data(market_data):
    assert market_data.snapshot_id == "snapshot-2026-01"
    assert market_data.observations[0].available_at is None
    assert market_data.observations[0].tradable_at is None


@scenario(FEATURE, "A decision batch carries selection without realized outcomes")
@pytest.mark.requirement("SP-028", "SP-029", "SP-030")
def test_prediction_batch_contract():
    pass


@given("a prediction and its accepted selection", target_fixture="prediction_selection")
def prediction_and_selection():
    api = _contracts()
    return _prediction(api), _selection(api)


@when("a PredictionBatch is created", target_fixture="decision_batch")
def create_prediction_batch(prediction_selection):
    api = _contracts()
    prediction, selection = prediction_selection
    return api.PredictionBatch(predictions=(prediction,), selections=(selection,))


@then("it links the selection and contains no realized outcome fields")
def verify_decision_batch(decision_batch):
    api = _contracts()
    serialized = api.to_primitive(decision_batch)
    assert serialized["predictions"][0]["prediction_id"] == "prediction-1"
    assert serialized["selections"][0]["prediction_id"] == "prediction-1"
    assert "outcomes" not in serialized
    assert "actual_return" not in json.dumps(serialized)


@scenario(FEATURE, "A VARD forecast with no defense candidate is not an abstention")
@pytest.mark.requirement("SP-029")
def test_vard_non_candidate_status():
    pass


@given("a VARD expected-return prediction above zero", target_fixture="vard_prediction")
def vard_positive_prediction():
    api = _contracts()
    return _prediction(
        api,
        prediction_id="vard-1",
        method_id="vard",
        variant_id="A",
        prediction_type="expected_return",
        prediction_value=0.01,
        reliability=api.ReliabilityEstimate(
            name="aleatoric_rank", value=0.4, unit="historical_rank"
        ),
    )


@when("the method records that no defense is needed", target_fixture="vard_selection")
def no_defense_needed(vard_prediction):
    api = _contracts()
    return _selection(
        api,
        prediction_id=vard_prediction.prediction_id,
        status="not_a_candidate",
        reason="no_defense_candidate",
    )


@then("the selection is a not-a-candidate status with an explicit reason")
def verify_vard_non_candidate(vard_selection):
    assert vard_selection.status.value == "not_a_candidate"
    assert vard_selection.reason == "no_defense_candidate"


@scenario(FEATURE, "A realized Outcome retains unknown source availability")
@pytest.mark.requirement("SP-030")
def test_outcome_preserves_unknown_availability():
    pass


@given("a prediction with a unique identifier", target_fixture="outcome_prediction")
def prediction_for_outcome():
    api = _contracts()
    return _prediction(api)


@when(
    "its realized Outcome has a maturity time but unknown source availability",
    target_fixture="outcome",
)
def realized_outcome_unknown_availability(outcome_prediction):
    api = _contracts()
    return api.Outcome(
        prediction_id=outcome_prediction.prediction_id,
        target_observed_start=date(2026, 1, 2),
        target_observed_end=date(2026, 1, 5),
        realized_return=0.02,
        realized_direction=1,
        realized_label=None,
        label_matured_at=date(2026, 1, 5),
        outcome_available_at=None,
    )


@then("the Outcome links to the prediction and leaves availability unknown")
def verify_outcome_unknown_availability(outcome, outcome_prediction):
    assert outcome.prediction_id == outcome_prediction.prediction_id
    assert outcome.label_matured_at == date(2026, 1, 5)
    assert outcome.outcome_available_at is None
    assert _contracts().to_primitive(outcome)["outcome_available_at"] is None


@scenario(FEATURE, "An Outcome without maturity cannot carry realized values")
@pytest.mark.requirement("SP-030", "SP-033")
def test_realized_outcome_requires_maturity():
    pass


@when(
    "its realized Outcome omits the label maturity time", target_fixture="outcome_error"
)
def missing_outcome_maturity(outcome_prediction):
    api = _contracts()
    with pytest.raises(api.ContractValidationError, match="label_matured_at") as error:
        api.Outcome(
            prediction_id=outcome_prediction.prediction_id,
            target_observed_start=date(2026, 1, 2),
            target_observed_end=date(2026, 1, 5),
            realized_return=0.02,
            realized_direction=1,
            realized_label=None,
            label_matured_at=None,
            outcome_available_at=None,
        )
    return error.value


@then("contract validation rejects the Outcome")
def verify_missing_maturity(outcome_error):
    assert "label_matured_at" in str(outcome_error)


@scenario(FEATURE, "A prediction information cutoff cannot follow its decision time")
@pytest.mark.requirement("SP-028", "SP-033")
def test_information_cutoff_must_precede_decision():
    pass


@given(
    "a prediction whose information cutoff follows its decision time",
    target_fixture="invalid_prediction_fields",
)
def future_information_prediction():
    return {"information_cutoff": date(2026, 1, 5)}


@when("the prediction is validated", target_fixture="prediction_error")
def validate_future_information(invalid_prediction_fields):
    api = _contracts()
    fields = {
        "prediction_id": "late-cutoff",
        "instrument": "XYZ",
        "method_id": "confidence",
        "variant_id": "default",
        "decision_time": date(2026, 1, 2),
        "information_cutoff": invalid_prediction_fields["information_cutoff"],
        "training_cutoff": None,
        "target_start": date(2026, 1, 2),
        "target_end": date(2026, 1, 5),
        "prediction_type": "binary_direction",
        "prediction_value": 1,
        "reliability": None,
        "diagnostics": {},
    }
    with pytest.raises(
        api.ContractValidationError, match="information_cutoff"
    ) as error:
        api.Prediction(**fields)
    return error.value


@then("contract validation rejects the impossible time order")
def verify_future_information_error(prediction_error):
    assert "information_cutoff" in str(prediction_error)


@scenario(FEATURE, "Undefined metrics preserve null and denominator semantics")
@pytest.mark.requirement("SP-031", "SP-033")
def test_metric_null_semantics():
    pass


@given("a metric with an empty denominator", target_fixture="empty_metric_fields")
def empty_denominator_metric():
    return {"name": "coverage", "value": None, "numerator": 0, "denominator": 0}


@when("it is recorded in Metrics", target_fixture="metrics")
def record_empty_metric(empty_metric_fields):
    api = _contracts()
    metric = api.Metric(
        **empty_metric_fields,
        denominator_definition="accepted predictions / eligible predictions",
    )
    return api.Metrics(items=(metric,))


@then("its value is null and its denominator definition is retained")
def verify_empty_metric(metrics):
    result = _contracts().to_primitive(metrics)["items"][0]
    assert result["value"] is None
    assert result["denominator"] == 0
    assert "eligible predictions" in result["denominator_definition"]


@pytest.mark.requirement("SP-026")
def test_shared_protocols_are_declared_for_consumed_capabilities():
    interfaces = _interfaces()
    for name in (
        "DataInput",
        "FeaturePreparation",
        "Predictor",
        "ReliabilityEstimator",
        "Selector",
        "SelectivePredictionMethod",
        "PredictionEvaluator",
    ):
        assert getattr(interfaces, name)._is_protocol


@pytest.mark.requirement("SP-027", "SP-033")
@pytest.mark.parametrize("prices", [[], [100.0, 101.0, 99.0]])
def test_market_data_rejects_empty_or_unordered_observations(prices):
    api = _contracts()
    dates = [date(2026, 1, 2), date(2026, 1, 1), date(2026, 1, 3)]
    observations = tuple(
        api.MarketObservation(session_date=dates[index], price=value)
        for index, value in enumerate(prices)
    )
    with pytest.raises(api.ContractValidationError):
        api.MarketData(
            instrument="XYZ",
            observations=observations,
            source_id="market-source",
            dataset_id="market-data-daily",
            snapshot_id="snapshot-2026-01",
            member="stocks/XYZ.csv",
            input_sha256="a" * 64,
            price_field="Close",
            frequency="daily",
        )


@pytest.mark.requirement("SP-028", "SP-030", "SP-033")
def test_batch_rejects_duplicate_prediction_ids_and_unknown_outcomes():
    api = _contracts()
    first = _prediction(api)
    second = _prediction(
        api, target_start=date(2026, 1, 3), target_end=date(2026, 1, 6)
    )
    selections = (
        _selection(api),
        _selection(api, reason="selected_by_rule"),
    )
    with pytest.raises(api.ContractValidationError, match="prediction_id"):
        api.PredictionBatch(
            predictions=(first, second),
            selections=selections,
        )

    batch = api.PredictionBatch(predictions=(first,), selections=(_selection(api),))
    unknown = api.Outcome(
        prediction_id="unknown",
        target_observed_start=date(2026, 1, 2),
        target_observed_end=date(2026, 1, 5),
        realized_return=0.01,
        realized_direction=1,
        realized_label=None,
        label_matured_at=date(2026, 1, 5),
        outcome_available_at=None,
    )
    with pytest.raises(api.ContractValidationError, match="prediction_id"):
        api.validate_outcome_links(batch, api.OutcomeBatch(outcomes=(unknown,)))


@pytest.mark.requirement("SP-028", "SP-033")
def test_timestamps_are_aware_and_numeric_values_are_finite():
    api = _contracts()
    with pytest.raises(api.ContractValidationError, match="timezone-aware"):
        api.MarketObservation(
            session_date=date(2026, 1, 2),
            price=100.0,
            observed_at=datetime(2026, 1, 2),
        )

    with pytest.raises(api.ContractValidationError, match="finite"):
        api.MarketObservation(
            session_date=date(2026, 1, 2),
            price=float("nan"),
        )

    aware = api.MarketObservation(
        session_date=date(2026, 1, 2),
        price=100.0,
        observed_at=datetime(2026, 1, 2, 16, tzinfo=UTC),
    )
    assert aware.observed_at.utcoffset().total_seconds() == 0


@pytest.mark.requirement("SP-028", "SP-033")
def test_prediction_type_value_encodings_are_validated():
    api = _contracts()
    with pytest.raises(api.ContractValidationError, match="binary_direction"):
        _prediction(api, prediction_value=2)
    with pytest.raises(api.ContractValidationError, match="class_labels"):
        _prediction(api, diagnostics={})
    with pytest.raises(api.ContractValidationError, match="sum to one"):
        _prediction(
            api,
            prediction_type="probability_distribution",
            prediction_value={"up": 0.7, "down": 0.2},
        )
    with pytest.raises(api.ContractValidationError, match="direction"):
        _prediction(api, prediction_type="direction", prediction_value=0)


@pytest.mark.requirement("SP-029")
def test_selection_accepts_all_declared_statuses_with_reasons():
    api = _contracts()
    selections = tuple(
        api.Selection(f"p{index}", status, f"reason_{index}")
        for index, status in enumerate(
            ("accepted", "rejected", "abstained", "not_applicable", "not_a_candidate")
        )
    )
    assert [item.status.value for item in selections] == [
        "accepted",
        "rejected",
        "abstained",
        "not_applicable",
        "not_a_candidate",
    ]
    assert all(item.reason for item in selections)


@pytest.mark.requirement("SP-027", "SP-033")
def test_snapshot_data_input_reuses_verified_loader(tmp_path):
    import yaml
    from selective_prediction.data import SnapshotDataInput

    price_file = tmp_path / "prices.csv"
    payload = b"Date,Close\n2026-01-02,100\n2026-01-05,101\n"
    price_file.write_bytes(payload)
    manifest_file = tmp_path / "snapshot.yaml"
    manifest_file.write_text(
        yaml.safe_dump(
            {
                "id": "snapshot-1",
                "source_id": "market-source",
                "dataset_version": "daily-v1",
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        )
    )

    data = SnapshotDataInput(manifest_file).load(
        price_file, instrument="XYZ", price_field="Close"
    )

    assert [item.session_date for item in data.observations] == [
        date(2026, 1, 2),
        date(2026, 1, 5),
    ]
    assert data.observations[0].available_at is None
    assert data.snapshot_id == "snapshot-1"
    assert data.input_sha256 == hashlib.sha256(payload).hexdigest()


@pytest.mark.requirement("SP-034", "SP-045", "SP-047")
def test_version_one_contract_serialization_preserves_legacy_fields():
    api = _contracts()
    prediction = _prediction(api)
    prediction_batch = api.PredictionBatch(
        predictions=(prediction,), selections=(_selection(api),)
    )
    serialized_prediction = api.to_primitive(prediction_batch)
    assert serialized_prediction["schema_version"] == 1
    assert set(serialized_prediction["predictions"][0]) == {
        "prediction_id",
        "instrument",
        "method_id",
        "variant_id",
        "decision_time",
        "information_cutoff",
        "training_cutoff",
        "target_start",
        "target_end",
        "prediction_type",
        "prediction_value",
        "reliability",
        "diagnostics",
    }

    metric_batch = api.Metrics(
        items=(api.Metric(name="cagr", value=0.1, method_id="legacy_strategy"),)
    )
    serialized_metric = api.to_primitive(metric_batch)
    assert serialized_metric["schema_version"] == 1
    assert set(serialized_metric["items"][0]) == {
        "name",
        "value",
        "numerator",
        "denominator",
        "denominator_definition",
        "method_id",
        "variant_id",
        "cohort_id",
        "window_id",
    }


@pytest.mark.requirement("SP-045", "SP-033")
def test_version_two_prediction_provenance_is_explicit_and_serialized():
    api = _contracts()
    parameters = inspect.signature(api.Prediction).parameters
    assert {
        "signal_available_at",
        "model_revision",
        "threshold_revision",
    } <= set(parameters)

    decision = datetime(2026, 1, 2, 21, 0, tzinfo=UTC)
    prediction = _prediction(
        api,
        decision_time=decision,
        information_cutoff=decision - timedelta(minutes=5),
        training_cutoff=decision - timedelta(days=1),
        signal_available_at=decision - timedelta(seconds=1),
        model_revision="rf-checkpoint-2026-01",
        threshold_revision="calibration-2026-01",
    )
    batch = api.PredictionBatch(
        predictions=(prediction,),
        selections=(_selection(api),),
        schema_version=2,
    )
    serialized = api.to_primitive(batch)
    assert serialized["schema_version"] == 2
    assert (
        serialized["predictions"][0]["signal_available_at"]
        == (decision - timedelta(seconds=1)).isoformat()
    )
    assert serialized["predictions"][0]["model_revision"] == "rf-checkpoint-2026-01"
    assert serialized["predictions"][0]["threshold_revision"] == "calibration-2026-01"

    unknown = _prediction(
        api,
        decision_time=decision,
        information_cutoff=decision,
        training_cutoff=None,
        signal_available_at=None,
        model_revision=None,
        threshold_revision=None,
    )
    unknown_batch = api.PredictionBatch(
        predictions=(unknown,),
        selections=(_selection(api),),
        schema_version=2,
    )
    unknown_json = api.to_primitive(unknown_batch)["predictions"][0]
    assert unknown_json["signal_available_at"] is None
    assert unknown_json["model_revision"] is None
    assert unknown_json["threshold_revision"] is None


@pytest.mark.requirement("SP-045", "SP-033")
def test_version_two_prediction_rejects_non_utc_availability_and_date_decisions():
    api = _contracts()
    parameters = inspect.signature(api.Prediction).parameters
    assert "signal_available_at" in parameters

    decision = datetime(2026, 1, 2, 21, 0, tzinfo=UTC)
    prediction = _prediction(
        api,
        decision_time=decision,
        information_cutoff=decision,
        training_cutoff=None,
        signal_available_at=datetime(
            2026, 1, 2, 16, 0, tzinfo=timezone(timedelta(hours=-5))
        ),
    )
    with pytest.raises(api.ContractValidationError, match="UTC"):
        api.PredictionBatch(
            predictions=(prediction,),
            selections=(_selection(api),),
            schema_version=2,
        )

    date_only = _prediction(
        api,
        signal_available_at=datetime(2026, 1, 2, 20, 0, tzinfo=UTC),
    )
    with pytest.raises(api.ContractValidationError, match="timestamp"):
        api.PredictionBatch(
            predictions=(date_only,),
            selections=(_selection(api),),
            schema_version=2,
        )


@pytest.mark.requirement("SP-047", "SP-033")
def test_version_two_metrics_keep_strategy_and_portfolio_identity_distinct():
    api = _contracts()
    parameters = inspect.signature(api.Metric).parameters
    assert {"strategy_id", "portfolio_id"} <= set(parameters)

    metrics = api.Metrics(
        items=(
            api.Metric(
                name="cagr",
                value=0.1,
                strategy_id="buy_and_hold_daily",
                portfolio_id="portfolio-1",
            ),
            api.Metric(
                name="cagr",
                value=0.2,
                strategy_id="momentum_daily",
                portfolio_id="portfolio-1",
            ),
        ),
        schema_version=2,
        currency="USD",
    )
    serialized = api.to_primitive(metrics)
    first = serialized["items"][0]
    assert serialized["schema_version"] == 2
    assert first["method_id"] is None
    assert first["strategy_id"] == "buy_and_hold_daily"
    assert first["portfolio_id"] == "portfolio-1"
    assert serialized["currency"] == "USD"

    with pytest.raises(api.ContractValidationError, match="strategy_id"):
        api.Metrics(
            items=(api.Metric(name="cagr", value=0.1, portfolio_id="portfolio-1"),),
            schema_version=2,
            currency="USD",
        )
    with pytest.raises(api.ContractValidationError, match="identity"):
        api.Metrics(items=(api.Metric(name="cagr", value=0.1),), schema_version=2)


@pytest.mark.requirement("SP-047", "SP-056")
def test_version_two_portfolio_metrics_require_and_serialize_currency():
    api = _contracts()
    item = api.Metric(
        name="total_return",
        value=0.2,
        strategy_id="dynamic",
        portfolio_id="portfolio-1",
    )
    metrics = api.Metrics(items=(item,), schema_version=2, currency="USD")
    assert api.to_primitive(metrics)["currency"] == "USD"
    with pytest.raises(api.ContractValidationError, match="currency"):
        api.Metrics(items=(item,), schema_version=2)
