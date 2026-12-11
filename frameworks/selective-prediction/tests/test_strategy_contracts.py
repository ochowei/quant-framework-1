import importlib.util
from datetime import UTC, date, datetime, timedelta

import pytest
from pytest_bdd import given, scenario, then, when


def _strategy_module():
    spec = importlib.util.find_spec("selective_prediction.strategy")
    assert spec is not None, "strategy contracts are not implemented"
    import selective_prediction.strategy as api

    return api


@scenario(
    "../features/strategy-contracts.feature",
    "A strategy without prediction signals emits valid decisions",
)
@pytest.mark.requirement("SP-032", "SP-033")
def test_vard_strategy_without_prediction_signals():
    pass


def _market_data():
    from selective_prediction.contracts import MarketData, MarketObservation

    closes = (
        (date(2026, 1, 29), 100.0),
        (date(2026, 1, 30), 101.0),
        (date(2026, 2, 2), 102.0),
        (date(2026, 2, 27), 104.0),
        (date(2026, 3, 2), 103.0),
        (date(2026, 3, 31), 105.0),
    )
    return MarketData(
        instrument="XYZ",
        observations=tuple(
            MarketObservation(session_date=session, price=price)
            for session, price in closes
        ),
        source_id="test-source",
        dataset_id="test-dataset",
        snapshot_id="test-snapshot",
        member="prices/XYZ.csv",
        input_sha256="b" * 64,
        price_field="Close",
        frequency="daily",
    )


def _daily_market_data():
    from selective_prediction.contracts import MarketData, MarketObservation

    return MarketData(
        instrument="XYZ",
        observations=(
            MarketObservation(session_date=date(2026, 1, 2), price=100.0),
            MarketObservation(session_date=date(2026, 1, 5), price=101.0),
        ),
        source_id="test-source",
        dataset_id="test-dataset",
        snapshot_id="test-snapshot",
        member="prices/XYZ.csv",
        input_sha256="c" * 64,
        price_field="Adj Close",
        frequency="daily",
        price_unit="USD",
        adjustment_semantics="total_return_proxy",
    )


def _version_two_batch(
    market_data,
    method_id,
    *,
    availability_offset=timedelta(minutes=-5),
    unknown_availability=False,
    prediction_type="binary_direction",
    instrument=None,
):
    from selective_prediction.contracts import (
        Prediction,
        PredictionBatch,
        ReliabilityEstimate,
        Selection,
        SelectionStatus,
    )

    predictions, selections = [], []
    sessions = [item.session_date for item in market_data.observations]
    for index, session in enumerate(sessions):
        decision_time = datetime(
            session.year, session.month, session.day, 21, 0, tzinfo=UTC
        )
        prediction_id = f"{method_id}:{session.isoformat()}"
        available_at = (
            None if unknown_availability else decision_time + availability_offset
        )
        predictions.append(
            Prediction(
                prediction_id=prediction_id,
                instrument=instrument or market_data.instrument,
                method_id=method_id,
                variant_id="baseline" if method_id == "always_up" else "default",
                decision_time=decision_time,
                information_cutoff=decision_time - timedelta(minutes=10),
                training_cutoff=None,
                target_start=session,
                target_end=sessions[index + 1] if index + 1 < len(sessions) else None,
                prediction_type=prediction_type,
                prediction_value=1,
                reliability=(
                    ReliabilityEstimate(
                        "fixed_confidence_score", 1.0, "fixed_acceptance_score"
                    )
                    if method_id == "always_up"
                    else ReliabilityEstimate("confidence_score", 0.85, "model_score")
                ),
                diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
                signal_available_at=available_at,
                model_revision=None if method_id == "always_up" else "model-r1",
                threshold_revision=None if method_id == "always_up" else "threshold-r1",
            )
        )
        selections.append(
            Selection(
                prediction_id=prediction_id,
                status=SelectionStatus.ACCEPTED,
                reason="always_accept" if method_id == "always_up" else "selected",
            )
        )
    return PredictionBatch(
        predictions=tuple(predictions),
        selections=tuple(selections),
        schema_version=2,
    )


@given(
    "a verified daily market series without prediction signals",
    target_fixture="strategy_data",
)
def strategy_data():
    return _market_data()


@when("the seven existing VARD allocations run", target_fixture="strategy_results")
def run_strategy(strategy_data):
    api = _strategy_module()
    return api.VardAllocationStrategy().run(strategy_data)


@then("Buy and Hold, Static 60%, MA120 and A through D are represented")
def verify_strategy_allocations(strategy_results):
    strategies = {item.strategy_id for item in strategy_results.results}
    assert strategies == {
        "buy_and_hold",
        "static_60",
        "ma120",
        "vard_a",
        "vard_b",
        "vard_c",
        "vard_d",
    }
    assert all(item.realized_return is None for item in strategy_results.results)
    static = [
        item for item in strategy_results.results if item.strategy_id == "static_60"
    ]
    assert [item.turnover for item in static] == [0.4, 0.0]
    assert [item.transaction_cost for item in static] == [0.0004, 0.0]


@scenario(
    "../features/strategy-contracts.feature",
    "A future market outcome is joined only during strategy evaluation",
)
@pytest.mark.requirement("SP-032", "SP-033")
def test_strategy_evaluator_uses_separate_outcomes():
    pass


@given(
    "strategy decisions and separately matured monthly returns",
    target_fixture="strategy_inputs",
)
def strategy_inputs():
    api = _strategy_module()
    results = api.VardAllocationStrategy().run(_market_data())
    outcomes = api.StrategyOutcomeBatch(
        outcomes=tuple(
            api.StrategyOutcome(
                result_id=result.result_id,
                target_observed_start=result.decision_time,
                target_observed_end=result.target_end,
                realized_return=0.02,
                label_matured_at=result.target_end,
                outcome_available_at=None,
            )
            for result in results.results
        )
    )
    return results, outcomes


@when(
    "strategy evaluation computes portfolio metrics", target_fixture="strategy_metrics"
)
def evaluate_strategy(strategy_inputs):
    api = _strategy_module()
    results, outcomes = strategy_inputs
    return api.VardStrategyEvaluator().evaluate(results, outcomes)


@then("it applies monthly exposure and transaction cost semantics")
def verify_strategy_metrics(strategy_metrics):
    import pandas as pd
    from selective_prediction.vard_strategy import strategy_metrics as legacy_metrics

    by_strategy = {}
    for metric in strategy_metrics.items:
        by_strategy.setdefault(metric.method_id, {})[metric.name] = metric
    assert set(by_strategy) == {
        "buy_and_hold",
        "static_60",
        "ma120",
        "vard_a",
        "vard_b",
        "vard_c",
        "vard_d",
    }
    assert by_strategy["buy_and_hold"]["transaction_cost"].value == 0
    assert by_strategy["static_60"]["transaction_cost"].value == pytest.approx(0.0004)
    assert by_strategy["static_60"]["cagr"].value is not None
    legacy_rows = pd.DataFrame(
        [
            {
                "target_month": "2026-02",
                "actual": 0.02,
                "below_ma120": False,
                **{f"accepted_{variant}": False for variant in "ABCD"},
            },
            {
                "target_month": "2026-03",
                "actual": 0.02,
                "below_ma120": False,
                **{f"accepted_{variant}": False for variant in "ABCD"},
            },
        ]
    )
    legacy = legacy_metrics(legacy_rows).set_index("strategy")
    assert by_strategy["static_60"]["cagr"].value == pytest.approx(
        legacy.loc["Static 60%", "cagr"]
    )
    assert by_strategy["static_60"]["mdd"].value == pytest.approx(
        legacy.loc["Static 60%", "mdd"]
    )


@pytest.mark.requirement("SP-032")
def test_strategy_decisions_do_not_accept_or_depend_on_outcomes():
    from selective_prediction.strategy import VardAllocationStrategy

    market_data = _market_data()
    strategy = VardAllocationStrategy()
    first = strategy.run(market_data)
    second = strategy.run(market_data, predictions=None)
    assert first == second
    assert all(result.realized_return is None for result in first.results)
    assert all(result.actual_exposure is None for result in first.results)


@scenario(
    "../features/strategy-contracts.feature",
    "One strategy accepts compatible version 2 signals from different methods",
)
@pytest.mark.requirement("SP-045", "SP-046")
def test_strategy_accepts_compatible_version_two_method_batches():
    pass


@given(
    "daily market data and compatible version 2 Up signals from two methods",
    target_fixture="version_two_composition_inputs",
)
def version_two_composition_inputs():
    data = _daily_market_data()
    return data, (
        _version_two_batch(data, "always_up"),
        _version_two_batch(data, "confidence"),
    )


@when(
    "the same Buy and Hold strategy runs with each method batch",
    target_fixture="version_two_composition_results",
)
def run_version_two_composition(version_two_composition_inputs):
    from selective_prediction.daily_strategy import BuyAndHoldStrategy

    data, batches = version_two_composition_inputs
    strategy = BuyAndHoldStrategy()
    return tuple(strategy.run(data, batch) for batch in batches)


@then("both batches produce the same full-exposure strategy decisions")
def verify_version_two_composition(version_two_composition_results):
    assert len(version_two_composition_results) == 2
    for result_batch in version_two_composition_results:
        assert [item.target_exposure for item in result_batch.results] == [1.0, 1.0]
        assert all(
            item.strategy_id == "buy_and_hold_daily" for item in result_batch.results
        )


@scenario(
    "../features/strategy-contracts.feature",
    "A strategy rejects a version 2 signal that is not yet available",
)
@pytest.mark.requirement("SP-045", "SP-046")
def test_strategy_rejects_future_version_two_signal():
    pass


@given(
    "a version 2 signal that becomes available after its decision time",
    target_fixture="future_version_two_signal",
)
def future_version_two_signal():
    data = _daily_market_data()
    return data, _version_two_batch(
        data, "confidence", availability_offset=timedelta(seconds=1)
    )


@when("Buy and Hold runs with that signal", target_fixture="unavailable_signal_error")
def run_future_version_two_signal(future_version_two_signal):
    from selective_prediction.contracts import ContractValidationError
    from selective_prediction.daily_strategy import BuyAndHoldStrategy

    data, batch = future_version_two_signal
    with pytest.raises(ContractValidationError, match="signal_available_at") as error:
        BuyAndHoldStrategy().run(data, batch)
    return error.value


@then("it rejects the unavailable signal explicitly")
def verify_unavailable_signal_error(unavailable_signal_error):
    assert "signal_available_at" in str(unavailable_signal_error)


@pytest.mark.requirement("SP-045", "SP-046")
@pytest.mark.parametrize(
    ("unknown_availability", "prediction_type", "instrument"),
    [
        (True, "binary_direction", None),
        (False, "expected_return", None),
        (False, "binary_direction", "OTHER"),
    ],
)
def test_buy_and_hold_rejects_unknown_or_incompatible_version_two_signals(
    unknown_availability, prediction_type, instrument
):
    from selective_prediction.contracts import ContractValidationError
    from selective_prediction.daily_strategy import BuyAndHoldStrategy

    data = _daily_market_data()
    batch = _version_two_batch(
        data,
        "confidence",
        unknown_availability=unknown_availability,
        prediction_type=prediction_type,
        instrument=instrument,
    )
    with pytest.raises(ContractValidationError):
        BuyAndHoldStrategy().run(data, batch)


@pytest.mark.requirement("SP-029", "SP-046")
@pytest.mark.parametrize(("accepted", "expected_exposure"), [(False, 1.0), (True, 0.6)])
def test_vard_selection_status_preserves_nondefensive_allocation(
    accepted, expected_exposure
):
    from selective_prediction.contracts import (
        Prediction,
        PredictionBatch,
        ReliabilityEstimate,
        Selection,
        SelectionStatus,
    )
    from selective_prediction.strategy import VardAllocationStrategy

    market_data = _market_data()
    decision_time = datetime(2026, 1, 30, 21, 0, tzinfo=UTC)
    prediction = Prediction(
        prediction_id="vard:A:XYZ:2026-01-30",
        instrument="XYZ",
        method_id="vard",
        variant_id="A",
        decision_time=decision_time,
        information_cutoff=decision_time - timedelta(minutes=5),
        training_cutoff=decision_time - timedelta(days=1),
        target_start=date(2026, 1, 30),
        target_end=date(2026, 2, 27),
        prediction_type="expected_return",
        prediction_value=-0.01,
        reliability=ReliabilityEstimate("aleatoric_variance", 0.4, "return_variance"),
        signal_available_at=decision_time - timedelta(seconds=1),
        model_revision="vard-model-r1",
        threshold_revision="vard-threshold-r1",
    )
    batch = PredictionBatch(
        predictions=(prediction,),
        selections=(
            Selection(
                prediction_id=prediction.prediction_id,
                status=(
                    SelectionStatus.ACCEPTED if accepted else SelectionStatus.REJECTED
                ),
                reason="vard_A_defense_selected"
                if accepted
                else "vard_A_filter_rejected",
            ),
        ),
        schema_version=2,
    )
    results = VardAllocationStrategy().run(market_data, batch)
    first_vard = next(
        item
        for item in results.results
        if item.strategy_id == "vard_a" and item.decision_time == date(2026, 1, 30)
    )
    assert first_vard.target_exposure == expected_exposure


@pytest.mark.requirement("SP-046")
def test_vard_strategy_rejects_future_version_two_availability():
    from selective_prediction.contracts import ContractValidationError
    from selective_prediction.strategy import VardAllocationStrategy

    data = _market_data()
    batch = _version_two_batch(
        _daily_market_data(), "confidence", availability_offset=timedelta(seconds=1)
    )
    with pytest.raises(ContractValidationError, match="signal_available_at"):
        VardAllocationStrategy().run(data, batch)


@pytest.mark.requirement("SP-046")
@pytest.mark.parametrize(
    ("method_id", "variant_id", "instrument", "prediction_type", "target_end"),
    [
        ("confidence", "A", "XYZ", "expected_return", date(2026, 2, 27)),
        ("vard", "AB", "XYZ", "expected_return", date(2026, 2, 27)),
        ("vard", "A", "OTHER", "expected_return", date(2026, 2, 27)),
        ("vard", "A", "XYZ", "binary_direction", date(2026, 2, 27)),
        ("vard", "A", "XYZ", "expected_return", date(2026, 3, 31)),
    ],
)
def test_vard_strategy_rejects_incompatible_version_two_signals(
    method_id, variant_id, instrument, prediction_type, target_end
):
    from selective_prediction.contracts import (
        ContractValidationError,
        Prediction,
        PredictionBatch,
        Selection,
        SelectionStatus,
    )
    from selective_prediction.strategy import VardAllocationStrategy

    data = _market_data()
    decision_time = datetime(2026, 1, 30, 21, 0, tzinfo=UTC)
    prediction = Prediction(
        prediction_id="incompatible:v2:vard",
        instrument=instrument,
        method_id=method_id,
        variant_id=variant_id,
        decision_time=decision_time,
        information_cutoff=decision_time - timedelta(minutes=5),
        training_cutoff=decision_time - timedelta(days=1),
        target_start=date(2026, 1, 30),
        target_end=target_end,
        prediction_type=prediction_type,
        prediction_value=1 if prediction_type == "binary_direction" else -0.01,
        diagnostics=(
            {"class_labels": {"0": "non_up", "1": "up"}}
            if prediction_type == "binary_direction"
            else {}
        ),
        signal_available_at=decision_time - timedelta(seconds=1),
        model_revision="model-r1",
        threshold_revision="threshold-r1",
    )
    batch = PredictionBatch(
        predictions=(prediction,),
        selections=(
            Selection(
                prediction_id=prediction.prediction_id,
                status=SelectionStatus.ACCEPTED,
                reason="selected",
            ),
        ),
        schema_version=2,
    )
    with pytest.raises(ContractValidationError, match="incompatible VARD signal"):
        VardAllocationStrategy().run(data, batch)
