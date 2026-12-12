"""Acceptance and contract tests for SP-045, SP-046, and SP-047."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
from dataclasses import fields
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest
import yaml
from pytest_bdd import given, scenario, then, when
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
    StrategyOutcome,
    StrategyOutcomeBatch,
)
from selective_prediction.interfaces import PredictionRequest

FEATURE = "../features/common-composition.feature"


def _composition():
    spec = importlib.util.find_spec("selective_prediction.composition")
    assert spec is not None, "common composition module is not implemented"
    return importlib.import_module("selective_prediction.composition")


def _daily_market_data(
    instrument: str = "XYZ",
    prices: tuple[float, ...] = (100.0, 102.0, 101.0, 105.0, 107.0),
    *,
    with_available_at: bool = False,
) -> MarketData:
    sessions = (
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 6),
        date(2025, 1, 7),
        date(2025, 1, 8),
    )[: len(prices)]
    observations = tuple(
        MarketObservation(
            session_date=session,
            price=price,
            available_at=(
                datetime(session.year, session.month, session.day, 21, 0, tzinfo=UTC)
                if with_available_at
                else None
            ),
        )
        for session, price in zip(sessions, prices, strict=True)
    )
    return MarketData(
        instrument=instrument,
        observations=observations,
        source_id="synthetic",
        dataset_id="market-data-daily",
        snapshot_id="synthetic-snap",
        member=f"stocks/{instrument}.csv",
        input_sha256="a" * 64,
        price_field="Adj Close",
        frequency="daily",
        price_unit="USD",
        adjustment_semantics="total_return_proxy",
    )


def _calendar_for(data: MarketData) -> dict:
    sessions = [obs.session_date.isoformat() for obs in data.observations]
    return {
        "id": "synthetic-exchange",
        "version": "1",
        "coverage_start": sessions[0],
        "coverage_end": "2025-01-09",
        "sessions": [*sessions, "2025-01-09"],
    }


class _SyntheticBinaryMethod:
    """Alternate compatible binary-direction method for swap verification."""

    def __init__(self, method_id: str = "alt_binary", variant_id: str = "v1"):
        self.method_id = method_id
        self.variant_id = variant_id

    def run(self, request: PredictionRequest) -> PredictionBatch:
        obs = request.market_data.observations
        preds = []
        sels = []
        for idx, item in enumerate(obs):
            next_day = obs[idx + 1].session_date if idx + 1 < len(obs) else None
            pid = f"{self.method_id}:{request.instrument}:{item.session_date}"
            value = 1 if idx % 2 == 0 else 0
            status = (
                SelectionStatus.ACCEPTED if value == 1 else SelectionStatus.REJECTED
            )
            preds.append(
                Prediction(
                    prediction_id=pid,
                    instrument=request.instrument,
                    method_id=self.method_id,
                    variant_id=self.variant_id,
                    decision_time=item.session_date,
                    information_cutoff=item.session_date,
                    training_cutoff=None,
                    target_start=item.session_date,
                    target_end=next_day,
                    prediction_type="binary_direction",
                    prediction_value=value,
                    reliability=ReliabilityEstimate("alt_score", 0.85, "model_score"),
                    diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
                )
            )
            sels.append(
                Selection(
                    pid,
                    status,
                    "signal_accepted"
                    if status is SelectionStatus.ACCEPTED
                    else "below_threshold",
                )
            )
        return PredictionBatch(tuple(preds), tuple(sels))


@scenario(FEATURE, "Compatible prediction methods can be swapped for one strategy")
@pytest.mark.requirement("SP-046")
def test_swappable_compatible_prediction_methods():
    pass


@given(
    "verified daily market observations and two compatible prediction methods",
    target_fixture="swap_context",
)
def swap_context():
    from selective_prediction.baseline import AlwaysUpMethod

    data = _daily_market_data()
    return {
        "data": data,
        "first_method": AlwaysUpMethod(),
        "first_settings": {
            "start": data.observations[0].session_date,
            "end": data.observations[-1].session_date,
            "calendar": _calendar_for(data),
        },
        "second_method": _SyntheticBinaryMethod(),
        "second_settings": {},
    }


@when(
    "both methods run with the same signal-driven strategy through the common composition entrypoint",
    target_fixture="swap_outputs",
)
def run_swapped_methods(swap_context):
    api = _composition()
    strategy = api.CompatibleSignalStrategy(strategy_id="binary_signal_long")
    first = api.compose_strategy_run(
        market_data=swap_context["data"],
        strategy=strategy,
        method=swap_context["first_method"],
        method_settings=swap_context["first_settings"],
    )
    second = api.compose_strategy_run(
        market_data=swap_context["data"],
        strategy=strategy,
        method=swap_context["second_method"],
        method_settings=swap_context["second_settings"],
    )
    return first, second


@then("both runs emit valid strategy decisions without modifying the strategy")
def verify_swapped_outputs(swap_outputs):
    first, second = swap_outputs
    assert len(first.strategy_results.results) == 5
    assert len(second.strategy_results.results) == 5
    assert [r.target_exposure for r in first.strategy_results.results] == [
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
    ]
    assert [r.target_exposure for r in second.strategy_results.results] == [
        1.0,
        0.0,
        1.0,
        0.0,
        1.0,
    ]
    assert first.predictions.predictions[0].method_id == "always_up"
    assert second.predictions.predictions[0].method_id == "alt_binary"


@scenario(
    FEATURE,
    "Incompatible prediction signals are rejected and no-signal strategies run directly",
)
@pytest.mark.requirement("SP-046")
def test_incompatible_signal_rejected_and_no_signal_runs():
    pass


@given(
    "verified daily market observations and an incompatible expected-return prediction batch",
    target_fixture="incompatible_context",
)
def incompatible_context():
    data = _daily_market_data()
    obs = data.observations[0]
    pred = Prediction(
        prediction_id="vard-1",
        instrument=data.instrument,
        method_id="vard",
        variant_id="A",
        decision_time=obs.session_date,
        information_cutoff=obs.session_date,
        training_cutoff=None,
        target_start=obs.session_date,
        target_end=data.observations[1].session_date,
        prediction_type="expected_return",
        prediction_value=-0.02,
        reliability=ReliabilityEstimate("aleatoric_variance", 0.1, "return_variance"),
    )
    batch = PredictionBatch(
        (pred,),
        (Selection("vard-1", SelectionStatus.ACCEPTED, "vard_A_defense_selected"),),
    )
    return data, batch


@when(
    "the signal-driven strategy validates the incompatible batch through the common composition entrypoint",
    target_fixture="incompatible_outcome",
)
def run_incompatible_and_no_signal(incompatible_context):
    from selective_prediction.daily_strategy import BuyAndHoldStrategy

    api = _composition()
    data, batch = incompatible_context
    strategy = api.CompatibleSignalStrategy(strategy_id="binary_signal_long")
    with pytest.raises(
        ContractValidationError, match="compatible|prediction_type"
    ) as exc:
        api.compose_strategy_run(
            market_data=data,
            strategy=strategy,
            predictions=batch,
        )
    no_signal = api.compose_strategy_run(
        market_data=data,
        strategy=BuyAndHoldStrategy(),
    )
    return exc.value, no_signal


@then("contract validation rejects the incompatible signal")
def verify_incompatible_error(incompatible_outcome):
    error, _ = incompatible_outcome
    assert isinstance(error, ContractValidationError)


@then("a no-signal strategy still executes directly without a prediction method")
def verify_no_signal_run(incompatible_outcome):
    _, no_signal = incompatible_outcome
    assert no_signal.predictions is None
    assert len(no_signal.strategy_results.results) == 5
    assert all(r.target_exposure == 1.0 for r in no_signal.strategy_results.results)


@scenario(FEATURE, "Later price changes do not alter earlier composed decisions")
@pytest.mark.requirement("SP-046", "SP-047")
def test_composed_decision_causality():
    pass


@given(
    "verified daily market observations with a fixed decision cutoff",
    target_fixture="causal_data",
)
def causal_data():
    return _daily_market_data(prices=(100.0, 102.0, 101.0, 105.0, 107.0))


@when(
    "prices after the cutoff are perturbed and the common composition entrypoint is rerun",
    target_fixture="causal_pair",
)
def rerun_with_perturbed_future(causal_data):
    api = _composition()
    strategy = api.CompatibleSignalStrategy(strategy_id="binary_signal_long")
    method = _SyntheticBinaryMethod()
    altered = _daily_market_data(prices=(100.0, 102.0, 101.0, 250.0, 40.0))
    first = api.compose_strategy_run(
        market_data=causal_data,
        strategy=strategy,
        method=method,
    )
    second = api.compose_strategy_run(
        market_data=altered,
        strategy=strategy,
        method=method,
    )
    return first, second


@then("earlier composed strategy decisions remain identical")
def verify_causal_pair(causal_pair):
    first, second = causal_pair
    assert first.strategy_results.results[:3] == second.strategy_results.results[:3]


@pytest.mark.requirement("SP-045")
def test_metric_supports_strategy_and_portfolio_attribution_while_preserving_v1():
    from selective_prediction.daily_strategy import (
        BuyAndHoldStrategy,
        DailyStrategyEvaluator,
        daily_strategy_outcomes,
    )
    from selective_prediction.strategy import (
        VardAllocationStrategy,
        VardStrategyEvaluator,
    )

    field_names = {f.name for f in fields(Metric)}
    assert {"strategy_id", "portfolio_id"}.issubset(field_names)

    m1 = Metric(name="total_return", value=0.1, strategy_id="s1", portfolio_id="p1")
    m2 = Metric(name="total_return", value=0.2, strategy_id="s2", portfolio_id="p1")
    m3 = Metric(name="total_return", value=0.3, strategy_id="s1", portfolio_id="p2")
    combined = Metrics((m1, m2, m3))
    assert combined.schema_version == 1
    assert len(combined.items) == 3

    with pytest.raises(ContractValidationError, match="unique"):
        Metrics((m1, m1))

    # V1 DailyStrategyEvaluator retains method_id=strategy_id AND sets strategy_id
    data = _daily_market_data()
    daily_res = BuyAndHoldStrategy().run(data)
    daily_out = daily_strategy_outcomes(daily_res, data)
    daily_metrics = DailyStrategyEvaluator(initial_capital=1000).evaluate(
        daily_res, daily_out
    )
    assert daily_metrics.schema_version == 1
    assert all(m.method_id == "buy_and_hold_daily" for m in daily_metrics.items)
    assert all(m.strategy_id == "buy_and_hold_daily" for m in daily_metrics.items)

    # V1 VardStrategyEvaluator retains method_id=strategy_id AND sets strategy_id
    monthly_obs = (
        MarketObservation(date(2026, 1, 30), 100.0),
        MarketObservation(date(2026, 2, 27), 102.0),
        MarketObservation(date(2026, 3, 31), 104.0),
    )
    mdata = MarketData(
        instrument="XYZ",
        observations=monthly_obs,
        source_id="s",
        dataset_id="d",
        snapshot_id="snap",
        member=None,
        input_sha256="b" * 64,
        price_field="Close",
        frequency="daily",
    )
    vard_res = VardAllocationStrategy().run(mdata)
    vard_out = StrategyOutcomeBatch(
        tuple(
            StrategyOutcome(
                result_id=r.result_id,
                target_observed_start=r.decision_time,
                target_observed_end=r.target_end,
                realized_return=0.02,
                label_matured_at=r.target_end,
                outcome_available_at=None,
            )
            for r in vard_res.results
        )
    )
    vard_metrics = VardStrategyEvaluator().evaluate(vard_res, vard_out)
    assert vard_metrics.schema_version == 1
    assert all(m.method_id == m.strategy_id for m in vard_metrics.items)
    assert all(m.strategy_id is not None for m in vard_metrics.items)


@pytest.mark.requirement("SP-046")
def test_prediction_availability_and_all_selection_statuses():
    api = _composition()
    field_names = {f.name for f in fields(Prediction)}
    assert {"signal_available_at", "model_version", "threshold_version"}.issubset(
        field_names
    )

    # signal_available_at cannot precede information_cutoff
    with pytest.raises(ContractValidationError, match="signal_available_at"):
        Prediction(
            prediction_id="p-bad-avail",
            instrument="XYZ",
            method_id="m",
            variant_id="v",
            decision_time=date(2025, 1, 3),
            information_cutoff=date(2025, 1, 3),
            training_cutoff=None,
            target_start=date(2025, 1, 3),
            target_end=date(2025, 1, 6),
            prediction_type="binary_direction",
            prediction_value=1,
            diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
            signal_available_at=date(2025, 1, 2),
        )

    # All five SP-029 SelectionStatus values: non-accepted must NEVER default to sell/short
    data = _daily_market_data()
    statuses = (
        SelectionStatus.ACCEPTED,
        SelectionStatus.REJECTED,
        SelectionStatus.ABSTAINED,
        SelectionStatus.NOT_APPLICABLE,
        SelectionStatus.NOT_A_CANDIDATE,
    )
    preds, sels = [], []
    for idx, (obs, status) in enumerate(zip(data.observations, statuses, strict=True)):
        pid = f"p-{idx}"
        val = None if status is SelectionStatus.ABSTAINED else 1
        preds.append(
            Prediction(
                prediction_id=pid,
                instrument=data.instrument,
                method_id="m",
                variant_id="v",
                decision_time=obs.session_date,
                information_cutoff=obs.session_date,
                training_cutoff=None,
                target_start=obs.session_date,
                target_end=data.observations[idx + 1].session_date
                if idx + 1 < len(data.observations)
                else None,
                prediction_type="binary_direction",
                prediction_value=val,
                reliability=ReliabilityEstimate("score", 0.9, "model_score"),
                diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
                signal_available_at=None,
                model_version="m-1.0",
                threshold_version="t-1.0",
            )
        )
        sels.append(Selection(pid, status, f"reason_{status.value}"))
    batch = PredictionBatch(tuple(preds), tuple(sels))

    # When require_known_availability=True, unknown signal_available_at must be rejected
    strict_compat = api.SignalCompatibility(
        prediction_types=("binary_direction",),
        require_known_availability=True,
    )
    with pytest.raises(ContractValidationError, match="signal_available_at"):
        api.validate_signal_compatibility(batch, strict_compat, market_data=data)

    # Default compatibility accepts unknown availability (disclosed as None) and keeps
    # non-accepted statuses at neutral (0.0 exposure), never short/negative
    strategy = api.CompatibleSignalStrategy(strategy_id="status_check")
    res = api.compose_strategy_run(
        market_data=data, strategy=strategy, predictions=batch
    )
    exposures = [r.target_exposure for r in res.strategy_results.results]
    assert exposures == [1.0, 0.0, 0.0, 0.0, 0.0]
    assert all(r.target_exposure >= 0.0 for r in res.strategy_results.results)

    # Explicit ignore policy allows incompatible signals without raising
    ignore_compat = api.SignalCompatibility(
        prediction_types=("direction",),
        on_incompatible="ignore",
    )
    filtered = api.validate_signal_compatibility(batch, ignore_compat, market_data=data)
    assert len(filtered.predictions) == 0


@pytest.mark.requirement("SP-047")
def test_public_method_exports_dataset_id_decision_times_and_two_stage_isolation(
    tmp_path,
):
    import selective_prediction as sp

    for name in (
        "AlwaysUpMethod",
        "ConfidenceMethod",
        "ShmmMethod",
        "TwoStageMethod",
        "VardMethod",
        "SignalCompatibility",
        "compose_strategy_run",
    ):
        assert hasattr(sp, name), f"{name} must be exported from selective_prediction"

    # dataset_id preservation in SnapshotDataInput
    price_file = tmp_path / "prices.csv"
    payload = b"Date,Close\n2025-01-02,100\n2025-01-03,101\n"
    price_file.write_bytes(payload)
    manifest_file = tmp_path / "snapshot.yaml"
    manifest_file.write_text(
        yaml.safe_dump(
            {
                "id": "snap-1",
                "dataset_id": "market-data-daily",
                "source_id": "synthetic",
                "dataset_version": "1.0",
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        )
    )
    loaded = sp.SnapshotDataInput(manifest_file).load(
        price_file, instrument="XYZ", price_field="Close"
    )
    assert loaded.dataset_id == "market-data-daily"

    # Two-Stage decision-only recent windows preserve the last horizon sessions without labels
    from selective_prediction import two_stage

    assert hasattr(two_stage, "build_decision_windows"), (
        "build_decision_windows is required for recent unmatured sessions"
    )
    dates = pd.bdate_range("2024-01-02", periods=110)
    prices = pd.Series(np.linspace(100.0, 120.0, len(dates)), index=dates)
    dec_windows = two_stage.build_decision_windows(prices, lookback=90, horizon=7)
    assert len(dec_windows.decision_dates) == 110 - 90 + 1
    assert dec_windows.decision_dates[-1] == dates[-1]
    assert pd.isna(dec_windows.target_end_dates[-1])

    # Fixed explicit split cutoff dates alongside default fractional split
    labeled = two_stage.build_windows(prices, lookback=10, horizon=3)
    date_split = two_stage.build_split_plan(
        len(prices),
        labeled.decision_indices,
        labeled.target_indices,
        split_dates={
            "m1_training_end": str(dates[40].date()),
            "m1_validation_end": str(dates[55].date()),
            "m2_training_end": str(dates[75].date()),
            "m2_model_validation_end": str(dates[85].date()),
            "m2_threshold_validation_end": str(dates[95].date()),
        },
        observation_dates=dates,
    )
    assert date_split["boundaries"]["m2_threshold_validation_end"] == 95
    assert len(date_split["indices"]["final_test"]) > 0

    # TwoStageMethod isolates per-instrument output_dir and propagates training_cutoff
    class _FakePrimary:
        def probabilities(
            self, windows, start_prices, *, horizon, movement_threshold, batch_size
        ):
            n = len(windows)
            return np.full(n, 0.7, dtype=np.float32), np.full(n, 0.1, dtype=np.float32)

    long_dates = pd.bdate_range("2023-01-02", periods=130)
    long_prices_a = _daily_market_data_from_series(
        "AAA",
        pd.Series(np.linspace(100.0, 130.0, len(long_dates)), index=long_dates),
        with_available_at=True,
    )
    long_prices_b = _daily_market_data_from_series(
        "BBB",
        pd.Series(np.linspace(50.0, 70.0, len(long_dates)), index=long_dates),
        with_available_at=True,
    )
    cfg = {
        "seed": 7,
        "data": {"lookback": 10, "horizon": 2, "movement_threshold": 0.001},
        "primary": {
            "model_id": "amazon/chronos-t5-tiny",
            "revision": "29d808298f1a62493e7b9a5e08529d0d930fa189",
            "samples": 5,
        },
        "reliability": {
            "risk_cap": 0.2,
            "minimum_coverage": 0.05,
            "minimum_training_samples": 9999,
            "variants": ["baseline"],
        },
    }
    shared_out = tmp_path / "two-stage-shared"
    method = sp.TwoStageMethod()
    batch_a = method.run(
        PredictionRequest(
            long_prices_a,
            "AAA",
            {"output_dir": shared_out, "config": cfg, "primary_model": _FakePrimary()},
        )
    )
    batch_b = method.run(
        PredictionRequest(
            long_prices_b,
            "BBB",
            {"output_dir": shared_out, "config": cfg, "primary_model": _FakePrimary()},
        )
    )
    assert (shared_out / "AAA" / "predictions.csv").is_file()
    assert (shared_out / "BBB" / "predictions.csv").is_file()
    assert batch_a.predictions[0].training_cutoff is not None
    assert batch_a.predictions[0].signal_available_at is not None
    assert batch_b.predictions[0].instrument == "BBB"

    # decision_times validation rejects mismatched dates
    with pytest.raises(ContractValidationError, match="decision_times"):
        method.run(
            PredictionRequest(
                long_prices_a,
                "AAA",
                {
                    "output_dir": tmp_path / "two-stage-bad-dt",
                    "config": cfg,
                    "primary_model": _FakePrimary(),
                },
                decision_times=(date(2099, 1, 1),),
            )
        )


def _daily_market_data_from_series(
    instrument: str, series: pd.Series, *, with_available_at: bool = False
) -> MarketData:
    observations = tuple(
        MarketObservation(
            session_date=ts.date(),
            price=float(val),
            available_at=(
                datetime(ts.year, ts.month, ts.day, 21, 0, tzinfo=UTC)
                if with_available_at
                else None
            ),
        )
        for ts, val in series.items()
    )
    return MarketData(
        instrument=instrument,
        observations=observations,
        source_id="synthetic",
        dataset_id="market-data-daily",
        snapshot_id="synthetic-snap",
        member=f"stocks/{instrument}.csv",
        input_sha256="c" * 64,
        price_field="Close",
        frequency="daily",
    )
