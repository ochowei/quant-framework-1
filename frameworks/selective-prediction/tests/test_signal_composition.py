"""Acceptance and unit tests for SP-045, SP-046, and SP-047."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.baseline import AlwaysUpMethod
from selective_prediction.contracts import (
    ContractValidationError,
    MarketData,
    MarketObservation,
    Metric,
    Metrics,
    Prediction,
    PredictionBatch,
    ReliabilityEstimate,
    Selection,
    SelectionStatus,
)
from selective_prediction.daily_strategy import BuyAndHoldStrategy
from selective_prediction.interfaces import PredictionRequest


def _sample_market_data(
    *,
    instrument: str = "SPY",
    with_future_availability: bool = False,
) -> MarketData:
    dates = (
        date(2026, 1, 2),
        date(2026, 1, 5),
        date(2026, 1, 6),
        date(2026, 1, 7),
    )
    prices = (100.0, 101.0, 102.0, 103.0)
    observations = []
    for index, (session, price) in enumerate(zip(dates, prices, strict=True)):
        available_at = None
        if with_future_availability and index == 2:
            available_at = date(2026, 1, 8)
        observations.append(
            MarketObservation(
                session_date=session,
                price=price,
                available_at=available_at,
            )
        )
    return MarketData(
        instrument=instrument,
        observations=tuple(observations),
        source_id="test-source",
        dataset_id="market-data-daily",
        snapshot_id="test-snapshot",
        member=f"etfs/{instrument}.csv",
        input_sha256="a" * 64,
        price_field="Adj Close",
        frequency="daily",
        price_unit="USD",
        adjustment_semantics="total_return_proxy",
    )


def _sample_calendar() -> dict:
    return {
        "id": "nyse-test",
        "version": "1.0",
        "coverage_start": "2026-01-02",
        "coverage_end": "2026-01-08",
        "sessions": [
            "2026-01-02",
            "2026-01-05",
            "2026-01-06",
            "2026-01-07",
            "2026-01-08",
        ],
    }


def _composition_api():
    from selective_prediction import composition

    return composition


@scenario(
    "../features/signal-composition.feature",
    "Compose compatible prediction methods with a single strategy",
)
@pytest.mark.requirement("SP-045")
def test_compose_compatible_methods_with_single_strategy():
    pass


@given(
    "verified daily market data and compatible predictions from distinct methods",
    target_fixture="compatible_inputs",
)
def compatible_inputs():
    market_data = _sample_market_data()
    always_up_batch = AlwaysUpMethod().run(
        PredictionRequest(
            market_data=market_data,
            instrument="SPY",
            settings={
                "start": date(2026, 1, 2),
                "end": date(2026, 1, 7),
                "calendar": _sample_calendar(),
            },
        )
    )
    confidence_like = PredictionBatch(
        predictions=(
            Prediction(
                prediction_id="conf:SPY:2026-01-02:0",
                instrument="SPY",
                method_id="confidence",
                variant_id="historical",
                decision_time=date(2026, 1, 2),
                information_cutoff=date(2026, 1, 2),
                training_cutoff=date(2025, 12, 31),
                target_start=date(2026, 1, 2),
                target_end=date(2026, 1, 5),
                prediction_type="binary_direction",
                prediction_value=1,
                reliability=ReliabilityEstimate(
                    "confidence_score", 0.92, "confidence_score"
                ),
                diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
            ),
            Prediction(
                prediction_id="conf:SPY:2026-01-05:1",
                instrument="SPY",
                method_id="confidence",
                variant_id="historical",
                decision_time=date(2026, 1, 5),
                information_cutoff=date(2026, 1, 5),
                training_cutoff=date(2025, 12, 31),
                target_start=date(2026, 1, 5),
                target_end=date(2026, 1, 6),
                prediction_type="binary_direction",
                prediction_value=0,
                reliability=ReliabilityEstimate(
                    "confidence_score", 0.45, "confidence_score"
                ),
                diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
            ),
        ),
        selections=(
            Selection(
                "conf:SPY:2026-01-02:0",
                SelectionStatus.ACCEPTED,
                "historical_calibration_threshold_met",
            ),
            Selection(
                "conf:SPY:2026-01-05:1",
                SelectionStatus.REJECTED,
                "below_historical_calibration_threshold",
            ),
        ),
    )
    return market_data, always_up_batch, confidence_like


@when(
    "the signals are composed with a single signal-following strategy",
    target_fixture="composed_outputs",
)
def run_composed_strategy(compatible_inputs):
    api = _composition_api()
    market_data, always_up_batch, confidence_like = compatible_inputs
    strategy = api.SignalFollowingStrategy(strategy_id="signal_follow_test")
    first = api.compose_strategy(market_data, strategy, predictions=always_up_batch)
    second = api.compose_strategy(market_data, strategy, predictions=confidence_like)
    return first, second


@then("each method produces valid strategy decisions without modifying the strategy")
def verify_composed_outputs(composed_outputs):
    first, second = composed_outputs
    assert len(first.results) == 4
    assert all(item.target_exposure == 1.0 for item in first.results)
    assert second.results[0].target_exposure == 1.0
    assert second.results[1].target_exposure == 0.0


@scenario(
    "../features/signal-composition.feature",
    "Reject incompatible or unavailable prediction signals explicitly",
)
@pytest.mark.requirement("SP-045")
def test_reject_incompatible_or_unavailable_signals():
    pass


@given(
    "verified daily market data and a PredictionBatch with an incompatible type or future available_at",
    target_fixture="incompatible_inputs",
)
def incompatible_inputs():
    market_data = _sample_market_data(with_future_availability=True)
    bad_batch = PredictionBatch(
        predictions=(
            Prediction(
                prediction_id="bad:SPY:2026-01-06:0",
                instrument="SPY",
                method_id="vard",
                variant_id="A",
                decision_time=date(2026, 1, 6),
                information_cutoff=date(2026, 1, 6),
                training_cutoff=date(2025, 12, 31),
                target_start=date(2026, 1, 6),
                target_end=date(2026, 1, 7),
                prediction_type="expected_return",
                prediction_value=-0.02,
            ),
        ),
        selections=(
            Selection(
                "bad:SPY:2026-01-06:0",
                SelectionStatus.ACCEPTED,
                "vard_A_defense_selected",
            ),
        ),
    )
    return market_data, bad_batch


@when(
    "the signals are validated for strategy composition",
    target_fixture="validation_error",
)
def validate_incompatible(incompatible_inputs):
    api = _composition_api()
    market_data, bad_batch = incompatible_inputs
    compatibility = api.SignalCompatibility(
        supported_prediction_types=("binary_direction", "direction"),
    )
    try:
        api.validate_signal_compatibility(market_data, bad_batch, compatibility)
    except ContractValidationError as exc:
        return exc
    return None


@then("contract validation fails explicitly without substituting a silent sell")
def verify_validation_error(validation_error):
    assert isinstance(validation_error, ContractValidationError)


@scenario(
    "../features/signal-composition.feature",
    "Execute a compatible strategy without prediction signals",
)
@pytest.mark.requirement("SP-045")
def test_execute_strategy_without_predictions():
    pass


@given(
    "verified daily market data and no prediction batch",
    target_fixture="no_signal_market_data",
)
def no_signal_market_data():
    return _sample_market_data()


@when(
    "a no-signal-capable strategy runs through the composition entry point",
    target_fixture="no_signal_results",
)
def run_without_signals(no_signal_market_data):
    api = _composition_api()
    strategy = BuyAndHoldStrategy()
    return api.compose_strategy(no_signal_market_data, strategy, predictions=None)


@then("it emits valid strategy decisions without requiring predictions")
def verify_no_signal_results(no_signal_results):
    assert len(no_signal_results.results) == 4
    assert all(item.target_exposure == 1.0 for item in no_signal_results.results)


@pytest.mark.requirement("SP-045")
def test_signal_compatibility_handles_all_selection_statuses():
    api = _composition_api()
    market_data = _sample_market_data()
    batch = PredictionBatch(
        predictions=(
            Prediction(
                prediction_id="p0",
                instrument="SPY",
                method_id="test",
                variant_id="v1",
                decision_time=date(2026, 1, 2),
                information_cutoff=date(2026, 1, 2),
                training_cutoff=None,
                target_start=date(2026, 1, 2),
                target_end=date(2026, 1, 5),
                prediction_type="direction",
                prediction_value=1,
            ),
            Prediction(
                prediction_id="p1",
                instrument="SPY",
                method_id="test",
                variant_id="v1",
                decision_time=date(2026, 1, 5),
                information_cutoff=date(2026, 1, 5),
                training_cutoff=None,
                target_start=date(2026, 1, 5),
                target_end=date(2026, 1, 6),
                prediction_type="direction",
                prediction_value=None,
            ),
            Prediction(
                prediction_id="p2",
                instrument="SPY",
                method_id="test",
                variant_id="v1",
                decision_time=date(2026, 1, 6),
                information_cutoff=date(2026, 1, 6),
                training_cutoff=None,
                target_start=date(2026, 1, 6),
                target_end=date(2026, 1, 7),
                prediction_type="direction",
                prediction_value=-1,
            ),
        ),
        selections=(
            Selection("p0", SelectionStatus.NOT_A_CANDIDATE, "no_candidate"),
            Selection("p1", SelectionStatus.ABSTAINED, "abstained"),
            Selection("p2", SelectionStatus.NOT_APPLICABLE, "not_applicable"),
        ),
    )
    strategy = api.SignalFollowingStrategy(strategy_id="signal_follow_status")
    results = api.compose_strategy(market_data, strategy, predictions=batch)
    assert all(item.target_exposure == 0.0 for item in results.results)


@pytest.mark.requirement("SP-046")
def test_metric_attribution_and_v1_compatibility():
    first = Metric(
        name="total_return",
        value=0.12,
        strategy_id="multi_asset_bh",
        portfolio_id="us_equities",
    )
    second = Metric(
        name="total_return",
        value=0.08,
        strategy_id="multi_asset_bh",
        portfolio_id="crypto_pair",
    )
    batch = Metrics(items=(first, second), schema_version=1)
    assert len(batch.items) == 2
    assert first.method_id is None
    assert first.strategy_id == "multi_asset_bh"
    assert first.portfolio_id == "us_equities"


@pytest.mark.requirement("SP-047")
def test_adapter_availability_boundary_and_two_stage_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from selective_prediction.adapters import (
        TwoStageMethod,
        filter_available_market_data,
    )

    market_data = _sample_market_data(with_future_availability=True)
    filtered = filter_available_market_data(market_data, cutoff=date(2026, 1, 6))
    assert [obs.session_date for obs in filtered.observations] == [
        date(2026, 1, 2),
        date(2026, 1, 5),
        date(2026, 1, 7),
    ]
    assert all(obs.available_at is None for obs in filtered.observations)

    recorded_dirs: list[Path] = []

    def fake_run_two_stage(
        prices,
        provenance,
        instrument,
        config,
        output_dir,
        **kwargs,
    ):
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        recorded_dirs.append(output)
        (output / "predictions.csv").write_text(
            "instrument,variant,decision_date,target_start_date,target_end_date,"
            "primary_direction,accepted,abstention_reason,reliability_score,p_up,p_down,reliability_threshold\n"
            f"{instrument},baseline,2026-01-02,2026-01-02,2026-01-05,1,True,,0.8,0.7,0.2,0.5\n",
            encoding="utf-8",
        )
        return {"status": "ok"}

    import selective_prediction.two_stage_runner as runner_mod

    monkeypatch.setattr(runner_mod, "run_two_stage", fake_run_two_stage)

    base_out = tmp_path / "shared_two_stage"
    for sym in ("SPY", "QQQ"):
        TwoStageMethod().run(
            PredictionRequest(
                market_data=_sample_market_data(instrument=sym),
                instrument=sym,
                settings={
                    "output_dir": base_out,
                    "isolate_instrument_output": True,
                    "config": {},
                },
            )
        )
    assert len(recorded_dirs) == 2
    assert recorded_dirs[0] != recorded_dirs[1]
    assert recorded_dirs[0].name == "SPY"
    assert recorded_dirs[1].name == "QQQ"
    assert datetime(2026, 1, 2, tzinfo=UTC).tzinfo is not None
